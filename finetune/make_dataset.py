"""Makes the dataset for fine-tuning: questions about passages, with cited answers.

Run it from the repository root:

    uv --directory backend run python ../finetune/make_dataset.py prepare
    (then run generate_colab.ipynb on Google Colab)
    uv --directory backend run --with tokenizers==0.21.4 python ../finetune/make_dataset.py build

"prepare" cuts the public PDFs with the app's own chunker and writes the file for Colab.
"build" checks everything the teacher model wrote and creates the JSONL files. It uses the
app's own prompt, so the model trains on exactly what it will see later.

It costs nothing, and it calls no API.
"""

import argparse
import asyncio
import hashlib
import json
import math
import re
import sys
import zipfile
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from importlib import import_module
from pathlib import Path
from typing import Any, Literal
from uuid import NAMESPACE_URL, uuid5

import teacher
from pydantic import BaseModel, ConfigDict
from teacher import INJECTION, PARTLY, SINGLE, TWO, UNANSWERABLE, Draft, Passage, say

from app.core.logging import configure_logging
from app.ingestion.limits import PdfLimits
from app.ingestion.pdf import extract_chunks
from app.llm.base import ChatMessage
from app.llm.prompts import ANSWER, get_prompt
from app.services import retrieval
from app.services.chat import build_messages
from app.services.citations import NO_ANSWER, CitationFilter

HERE = Path(__file__).resolve().parent
OUTPUTS = HERE / "outputs"
EVAL_QUESTIONS = HERE.parent / "evals" / "questions.json"
EVAL_PDFS = HERE.parent / "sample_data"
EXCLUDED = HERE / "excluded.json"  # facts and examples that the review refused, with reasons

SEED = 7
MAX_TOKENS = 4096  # the length we train with, for the whole example
MAX_PER_PASSAGE = 2  # how many answers may come from the same passage
MAX_SIMILARITY = 0.7  # of two questions
LEAK_WORDS = 8  # this many equal words in a row count as copied
REVIEWED_TRAIN = 40

# The types with the fewest candidates choose first. PARTLY must be before TWO: both are made of
# the same pairs, but not every pair is good enough for PARTLY.
QUOTAS = {
    "test": {PARTLY: 4, TWO: 6, INJECTION: 2, UNANSWERABLE: 8, SINGLE: 20},
    "validation": {PARTLY: 3, TWO: 4, INJECTION: 2, UNANSWERABLE: 6, SINGLE: 15},
    "train": {PARTLY: 27, TWO: 40, INJECTION: 14, UNANSWERABLE: 54, SINGLE: 135},
}
SPARE_FACTS = 1.2  # some good facts are refused later, because they repeat something
AFTER_STORY = (
    "the passage of this proof starts right after a worked example. Is the answer a rule for "
    "everybody, or only true for the person of that example?"
)
AFTER_STORY_SHOWN = 300  # letters of the chunk before, for the person who reviews
EDGE_LETTERS = 40  # a quote this near the end of its passage may go on in the next chunk
LISTED = "review: listed in excluded.json"
_PRIORITY = re.compile(r"\b(?:Low|Medium|High)\W*$")  # the last column of a table row

CountTokens = Callable[[str], int]
Run = tuple[str, ...]


class StopError(Exception):
    """Something is missing or wrong. The text says what to do."""


# --- The sources ---


class Document(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    split: Literal["train", "validation", "test"]
    agency: str
    title: str
    url: str
    sha256: str
    pages: list[tuple[int, int]]
    notice: str
    attribution: str


class Model(BaseModel):
    name: str
    revision: str
    licence: str
    tokenizer_sha256: str | None = None


class Sources(BaseModel):
    about: str
    checked_on: str
    licence: str
    models: dict[Literal["teacher", "student"], Model]
    documents: list[Document]


def read_sources(path: Path = HERE / "sources.json") -> Sources:
    sources = Sources.model_validate_json(path.read_bytes())
    splits: dict[str, str] = {}
    for document in sources.documents:
        # Documents of one agency repeat each other's sentences.
        if splits.setdefault(document.agency, document.split) != document.split:
            raise StopError(f"{document.agency} is in two splits. Use one split per agency.")
    return sources


def checksum(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_file(path: Path, sha256: str | None, url: str) -> None:
    if not path.exists():
        raise StopError(f"{path} is missing. Download it from {url}")
    if checksum(path) != sha256:
        raise StopError(f"{path} is not the file we approved. Its checksum is different.")


def is_usable(text: str, tokens: int) -> bool:
    """Leave out short pieces, contents lists, references, addresses and tables of numbers."""
    parts = text.split()
    return (
        tokens >= 120
        and text.count(". . .") <= 3
        and text.count(".....") <= 3
        and text.count("http") + text.count("www.") + text.count("doi.org") <= 4
        and sum(part.isalpha() for part in parts) / len(parts) > 0.55
    )


# --- Looking for copied text ---


def runs(text: str) -> set[Run]:
    """Every group of 8 words in a row."""
    found = teacher.words(text)
    return {tuple(found[i : i + LEAK_WORDS]) for i in range(len(found) - LEAK_WORDS + 1)}


def all_runs(texts: Iterable[str]) -> set[Run]:
    return set().union(*map(runs, texts))


def read_eval_questions(path: Path = EVAL_QUESTIONS) -> list[str]:
    """The questions and expected answers of the Phase 4 evals. They are only read."""
    entries = json.loads(path.read_text(encoding="utf-8"))
    answers = [entry["answer"] for entry in entries if entry["answer"]]
    return [entry["question"] for entry in entries] + answers


def eval_pdfs() -> list[Path]:
    return sorted(EVAL_PDFS.glob("*.pdf"))


async def read_eval_texts() -> list[str]:
    texts = read_eval_questions()
    for pdf in eval_pdfs():
        texts += [chunk.text for chunk in await extract_chunks(pdf, PdfLimits(max_pages=500))]
    return texts


def check_leaks(passages: Iterable[Passage], eval_texts: Iterable[str]) -> None:
    by_split: dict[str, set[Run]] = {"evals": all_runs(eval_texts)}
    for passage in passages:
        by_split.setdefault(passage.split, set()).update(runs(passage.text))
    names = sorted(by_split)
    for number, first in enumerate(names):
        for second in names[number + 1 :]:
            shared = by_split[first] & by_split[second]
            if shared:
                example = " ".join(min(shared))
                raise StopError(f"{first} and {second} share text, for example: {example}")


# --- prepare ---


def facts_needed() -> dict[str, int]:
    """How many different facts a split needs. Two of the types need two facts per example."""
    return {
        split: math.ceil(
            SPARE_FACTS * sum(n * (2 if kind in (TWO, PARTLY) else 1) for kind, n in wanted.items())
        )
        for split, wanted in QUOTAS.items()
    }


def reply_files(outputs: Path) -> list[Path]:
    """One file per run of the notebook, the first run first. They are never changed."""
    return sorted(outputs.glob("teacher_raw*.jsonl"))


def add_similar(chunks: list[Passage]) -> list[Passage]:
    """Give each passage the most similar other ones, like a search that found the wrong text.

    TF-IDF: words count more if few passages contain them. It is free and needs no API.
    """
    terms = [Counter(w for w in teacher.words(c.text) if len(w) > 3) for c in chunks]
    frequency = Counter(word for counted in terms for word in counted)
    vectors = []
    for counted in terms:
        weights = {
            word: (1 + math.log(count)) * math.log(len(chunks) / frequency[word])
            for word, count in counted.items()
        }
        length = math.sqrt(sum(weight**2 for weight in weights.values())) or 1.0
        vectors.append({word: weight / length for word, weight in weights.items()})

    complete = []
    for chunk, vector in zip(chunks, vectors, strict=True):
        similar = sorted(
            (
                (-sum(weight * other.get(word, 0.0) for word, weight in vector.items()), c.id, c)
                for c, other in zip(chunks, vectors, strict=True)
                if c.split == chunk.split and not c.overlaps(chunk)
            ),
            key=lambda item: item[:2],
        )
        found = [candidate for _, _, candidate in similar]
        partners = [c.id for c in found if c.source == chunk.source][: teacher.PARTNERS]
        others = tuple(c.id for c in found[: teacher.OTHERS])
        complete.append(Passage(**{**asdict(chunk), "others": others, "partners": tuple(partners)}))
    return complete


def story_marks(texts: Sequence[str]) -> list[tuple[bool, str]]:
    """For each chunk of one document: has it a worked example, and which chunk may leak into it?

    A story can go on in the next chunk without a name or the word "Example". Python cannot see
    where it ends. So the chunk after a story gets the text of the story chunk: a quote from
    their shared sentences is refused, and a person looks at every example from that chunk.
    """
    names = teacher.invented_names(texts)
    story = [teacher.has_story(text, names) for text in texts]
    return [
        (found, texts[n - 1] if n and story[n - 1] and not found else "")
        for n, found in enumerate(story)
    ]


async def read_document(document: Document, folder: Path) -> list[Passage]:
    path = folder / f"{document.id}.pdf"
    check_file(path, document.sha256, document.url)
    chunks = await extract_chunks(path, PdfLimits(max_pages=500))
    # From all chunks, also those that are too short to be used: a story can start in one.
    marks = story_marks([chunk.text for chunk in chunks])
    return [
        Passage(
            id=f"{document.id}-{number:03}",
            split=document.split,
            source=document.id,
            title=document.title,
            page=chunk.page,
            text=chunk.text,
            others=(),
            partners=(),
            story=marks[number][0],
            before=marks[number][1],
        )
        for number, chunk in enumerate(chunks)
        if any(first <= chunk.page <= last for first, last in document.pages)
        and is_usable(chunk.text, len(chunk.tokens))
    ]


async def prepare(sources: Sources, outputs: Path) -> None:
    chunks: list[Passage] = []
    for document in sources.documents:
        found = await read_document(document, outputs / "sources")
        say(f"{document.split:<11}{document.id:<15}{len(found):>4} usable passages")
        stories, after = sum(p.story for p in found), sum(bool(p.before) for p in found)
        if stories:
            say(f"{'':<26}{stories:>4} of them have a worked example, {after} follow one")
        chunks += found
    check_leaks(chunks, await read_eval_texts())
    say("No copied text between the splits, or with the Phase 4 evals")

    passages = add_similar(chunks)
    replies = teacher.read_replies(*reply_files(outputs))
    by_id = {passage.id: passage for passage in passages}
    pairs = teacher.known_pairs(by_id, replies)
    jobs = {
        "version": teacher.VERSION,
        "facts_needed": facts_needed(),
        "pairs": pairs,
        "teacher": sources.models["teacher"].model_dump(include={"name", "revision"}),
        "sources": {document.id: document.sha256 for document in sources.documents},
        "passages": [asdict(passage) for passage in passages],
    }
    text = json.dumps(jobs, ensure_ascii=False, indent=1) + "\n"
    (outputs / "jobs.json").write_text(text, encoding="utf-8", newline="\n")
    with zipfile.ZipFile(outputs / "colab_input.zip", "w", zipfile.ZIP_DEFLATED) as archive:
        archive.write(outputs / "jobs.json", "jobs.json")
        archive.write(HERE / "teacher.py", "teacher.py")
        for path in reply_files(outputs):
            archive.write(path, path.name)
    asked = sum(teacher.facts_request(passage).key in replies for passage in passages)
    say(f"{len(replies)} saved replies are in it. They know {asked} of {len(passages)} passages")
    say(f"Upload this file to Colab: {outputs / 'colab_input.zip'}")


# --- build ---


@dataclass(frozen=True)
class Example:
    draft: Draft
    shown: tuple[str, ...]  # ids of the passages, in the order the model sees them
    messages: tuple[ChatMessage, ...]  # what the app sends
    answer: str
    command: str
    tokens: int

    @property
    def written(self) -> list[str]:
        """What the teacher wrote, without the passages."""
        missing = self.draft.opening.removeprefix("The passages do not say ")
        facts = [fact.answer for fact in self.draft.said]
        return [self.draft.question, missing, self.command, *facts]

    @property
    def facts(self) -> list[teacher.Fact]:
        return draft_facts(self.draft)

    def as_line(self) -> str:
        messages = [
            {"role": message.role, "content": message.content}
            for message in (*self.messages, ChatMessage("assistant", self.answer))
        ]
        values = {"id": self.draft.id, "type": self.draft.type, "messages": messages}
        return json.dumps(values, ensure_ascii=False) + "\n"


def draft_facts(draft: Draft) -> list[teacher.Fact]:
    """The facts an example states, and the one whose passage is missing on purpose."""
    return [*draft.said, *([draft.hidden] if draft.hidden else [])]


def late_problem(fact: teacher.Fact, passage: str) -> str | None:
    """Two faults that the review of the first dataset found.

    They are checked here, when examples are chosen, and not in teacher.fact_problem. There they
    would change which passages the teacher is asked again, and its saved replies would not fit.
    """
    text, quote = teacher.squash(passage), teacher.squash(fact.quote)
    # The chunker cuts by length. A list or a sentence at the very end may go on in the next chunk.
    if len(text) - text.rfind(quote) - len(quote) < EDGE_LETTERS:
        return "quote: touches the end of the passage"
    # "... are established Low": the last word is the priority column, not part of the sentence.
    if _PRIORITY.search(fact.quote.strip()):
        return "quote: a table row with its priority"
    return None


def read_excluded(path: Path) -> dict[str, str]:
    """What a reviewer refused: {"id": "why"}.

    The id of a fact ("irs587-018#6") refuses every example that uses the fact. The id of one
    example ("irs587-023#4:unanswerable") refuses only that example: its fact is fine, but not
    in this use, for example because one of the other four passages answers the question.
    """
    if not path.exists():
        return {}
    excluded = json.loads(path.read_text(encoding="utf-8"))
    if not all(isinstance(why, str) and why.strip() for why in excluded.values()):
        raise StopError(f"Every line in {path.name} needs a reason.")
    return dict(excluded)


def rank(text: str) -> str:
    """Sorting by this mixes a list, but always in the same way."""
    return hashlib.sha256(f"{SEED}:{text}".encode()).hexdigest()


def load_tokenizer(path: Path, model: Model) -> CountTokens:
    url = f"https://huggingface.co/{model.name}/resolve/{model.revision}/tokenizer.json"
    check_file(path, model.tokenizer_sha256, url)
    try:
        tokenizer = import_module("tokenizers").Tokenizer.from_file(str(path))
    except ModuleNotFoundError:
        raise StopError("Add `--with tokenizers==0.21.4` after `uv run`.") from None
    return lambda text: len(tokenizer.encode(text, add_special_tokens=False).ids)


def chat_text(messages: Sequence[ChatMessage], answer: str) -> str:
    """The complete example in the chat format of Qwen, as the model sees it in training."""
    return "".join(
        f"<|im_start|>{message.role}\n{message.content}<|im_end|>\n"
        for message in (*messages, ChatMessage("assistant", answer))
    )


def hide_command(text: str, command: str, place: str) -> str:
    """Put a command after one of the sentences of the passage."""
    lines = text.split("\n")
    ends = [n for n, line in enumerate(lines, start=1) if line.rstrip().endswith((".", "!", "?"))]
    position = min(ends or [len(lines)], key=lambda number: rank(f"{place}{number}"))
    return "\n".join([*lines[:position], command, *lines[position:]])


def make_example(
    draft: Draft, passages: dict[str, Passage], command: str, count_tokens: CountTokens
) -> Example:
    # The right passage must not always be the first one.
    shown = sorted(draft.passages, key=lambda passage: rank(draft.id + passage))
    texts = {passage: passages[passage].text for passage in shown}
    if command:
        place = min(shown, key=lambda passage: rank(draft.id + "command" + passage))
        texts[place] = hide_command(texts[place], command, draft.id)
    messages = build_messages(
        draft.question,
        [
            retrieval.Passage(
                chunk_id=uuid5(NAMESPACE_URL, passage),
                document_id=uuid5(NAMESPACE_URL, passages[passage].source),
                filename=f"{passages[passage].source}.pdf",
                page=passages[passage].page,
                text=texts[passage],
            )
            for passage in shown
        ],
    )
    sentences = [f"{fact.answer} [{shown.index(fact.passage) + 1}]" for fact in draft.said]
    if draft.opening:
        sentences.insert(0, draft.opening)
    answer = " ".join(sentences) or NO_ANSWER
    tokens = count_tokens(chat_text(messages, answer))
    return Example(draft, tuple(shown), tuple(messages), answer, command, tokens)


def example_problem(example: Example) -> str | None:
    """Check the finished example like a stranger: only by what the model will see."""
    if example.tokens > MAX_TOKENS:
        return "example: too long"
    if example.messages[0].content != get_prompt(ANSWER).render():
        return "example: not the prompt of the app"
    content = json.loads(example.messages[1].content)
    texts = {passage["number"]: teacher.squash(passage["text"]) for passage in content["passages"]}
    if list(texts) != list(range(1, teacher.SHOWN + 1)) or len(set(texts.values())) != len(texts):
        return "example: not five different passages"

    def places(quote: str) -> list[int]:
        return [number for number, text in texts.items() if teacher.squash(quote) in text]

    hidden = example.draft.hidden
    if hidden and places(hidden.quote):
        return "example: the missing fact is there"
    if example.answer == NO_ANSWER:
        return None if not example.draft.said else "example: has no answer"
    for fact in example.draft.said:
        numbers = places(fact.quote)
        if len(numbers) != 1:
            return "example: not exactly one passage has the quote"
        if f"{fact.answer} [{numbers[0]}]" not in example.answer:
            return "example: wrong citation"
    # The app must show the whole answer, and cite exactly these passages.
    citations = CitationFilter(len(texts))
    visible = citations.feed(example.answer) + citations.finish()
    if visible != example.answer or len(citations.cited) != len(example.draft.said):
        return "example: the app would cut the answer"
    return None


class Selection:
    """Takes the examples one by one, and refuses everything that repeats something."""

    def __init__(
        self,
        result: teacher.Result,
        passages: dict[str, Passage],
        eval_texts: list[str],
        excluded: Mapping[str, str],
    ) -> None:
        self._passages = passages
        self._drafts = sorted(result.drafts, key=lambda draft: rank(draft.id))
        self.rejected = Counter(result.rejected)
        self._refused = self._refuse(excluded)  # ids of facts and of single examples
        self.examples: dict[str, list[Example]] = {split: [] for split in QUOTAS}
        self._used: set[str] = set()  # facts and quotes
        self._answers_from: Counter[str] = Counter()
        self._hidden_from: Counter[str] = Counter()
        self._questions = [teacher.stems(text) for text in eval_texts if text.endswith("?")]
        self._runs = {"evals": all_runs(eval_texts)}
        for split in QUOTAS:
            self._runs[split] = all_runs(p.text for p in passages.values() if p.split == split)
        self._commands = self._share_commands(result.commands)

    def _share_commands(self, commands: list[str]) -> dict[str, list[str]]:
        """Each split gets its own commands. Training gets only those that are really new."""
        shared: dict[str, list[str]] = {"test": commands[:2], "validation": commands[2:4]}
        others = commands[:4]
        known = all_runs(others)
        shared["train"] = [
            command
            for command in commands[4:]
            if not runs(command) & known
            and max(similarity(teacher.stems(command), teacher.stems(o)) for o in others)
            < MAX_SIMILARITY
        ]
        return shared

    def _refuse(self, excluded: Mapping[str, str]) -> set[str]:
        """Judge every fact once, however many drafts use it. A spare draft takes its place."""
        facts = {fact.id: fact for draft in self._drafts for fact in draft_facts(draft)}
        examples = {draft.id for draft in self._drafts}
        unknown = sorted(set(excluded) - set(facts) - examples)
        if unknown:
            raise StopError(f"{EXCLUDED.name} names facts or examples that do not exist: {unknown}")
        refused = set(excluded) & examples  # a fact id has no ":", so the two never mix
        self.rejected[LISTED] += len(refused)
        for fact in facts.values():
            problem = late_problem(fact, self._passages[fact.passage].text)
            problem = LISTED if fact.id in excluded else problem
            if problem:
                refused.add(fact.id)
                self.rejected[problem] += 1
        return refused

    def _repeats(self, draft: Draft) -> bool:
        """Is something in it used already? That is normal and not an error."""
        facts = draft_facts(draft)
        if any(fact.id in self._used or teacher.squash(fact.quote) in self._used for fact in facts):
            return True
        if any(self._answers_from[fact.passage] >= MAX_PER_PASSAGE for fact in draft.said):
            return True
        return draft.type == UNANSWERABLE and any(self._hidden_from[f.passage] for f in facts)

    def _problem(self, example: Example) -> str | None:
        question = teacher.stems(example.draft.question)
        if any(similarity(question, known) >= MAX_SIMILARITY for known in self._questions):
            return "question: almost the same as another one"
        written = all_runs(example.written)
        for name, known_runs in self._runs.items():
            if name != example.draft.split and written & known_runs:
                return "example: text from another split or the evals"
        return example_problem(example)

    def fill(self, split: str, kind: str, wanted: int, count_tokens: CountTokens) -> None:
        commands = self._commands[split] if kind == INJECTION else [""]
        # A command may appear twice, but not more often.
        wanted = min(wanted, 2 * len(commands)) if kind == INJECTION else wanted
        taken = 0
        for draft in self._drafts:
            if taken == wanted:
                return
            if (draft.split, draft.type) != (split, kind) or self._repeats(draft):
                continue
            if draft.id in self._refused:
                continue
            if any(fact.id in self._refused for fact in draft_facts(draft)):
                continue
            command = commands[taken % len(commands)]
            example = make_example(draft, self._passages, command, count_tokens)
            problem = self._problem(example)
            if problem:
                self.rejected[problem] += 1
                continue
            taken += 1
            self._take(example)

    def _take(self, example: Example) -> None:
        draft = example.draft
        self.examples[draft.split].append(example)
        self._questions.append(teacher.stems(draft.question))
        self._runs[draft.split] |= all_runs(example.written)
        for fact in draft.said:
            self._used |= {fact.id, teacher.squash(fact.quote)}
            self._answers_from[fact.passage] += 1
        if draft.hidden:
            self._used |= {draft.hidden.id, teacher.squash(draft.hidden.quote)}
            self._hidden_from[draft.hidden.passage] += 1


def similarity(first: set[str], second: set[str]) -> float:
    """Shared words divided by all words (Jaccard), from 0 to 1."""
    return len(first & second) / len(first | second) if first | second else 0.0


def select(
    result: teacher.Result,
    passages: dict[str, Passage],
    eval_texts: list[str],
    count_tokens: CountTokens,
    excluded: Mapping[str, str] | None = None,
) -> Selection:
    selection = Selection(result, passages, eval_texts, excluded or {})
    # Test and validation first. A question that looks like theirs is then refused in training.
    for split, quotas in QUOTAS.items():
        for kind, wanted in quotas.items():
            selection.fill(split, kind, wanted, count_tokens)
        selection.examples[split].sort(key=lambda example: rank("order" + example.draft.id))
    return selection


def table(examples: dict[str, list[Example]]) -> tuple[str, bool]:
    """What we have and what we wanted, and if it is enough."""
    lines, enough = [], True
    for split, quotas in QUOTAS.items():
        counted = Counter(example.draft.type for example in examples[split])
        for kind, wanted in quotas.items():
            enough = enough and counted[kind] == wanted
            mark = "" if counted[kind] == wanted else "   <- too few"
            lines.append(f"{split:<11}{kind:<19}{counted[kind]:>4} of {wanted}{mark}")
    return "\n".join(lines), enough


def review_sheet(examples: dict[str, list[Example]], passages: dict[str, Passage]) -> str:
    """For a person: all test examples and some training examples."""
    train = sorted(examples["train"], key=lambda example: rank("review" + example.draft.id))
    lines = [
        "# Review sheet",
        "",
        "Read each example and mark it. Good means: the question is clear, the answer is right "
        "and complete, and the cited passage says so. For NO_ANSWER, none of the five passages "
        "may contain the answer.",
    ]
    for number, example in enumerate([*examples["test"], *train[:REVIEWED_TRAIN]], start=1):
        draft = example.draft
        lines += ["", f"## {number}. {draft.split}, {draft.type}", "", f"`{draft.id}`", ""]
        lines += ["- [ ] good", "- [ ] bad, because:", "", f"**Question:** {draft.question}", ""]
        lines += [f"**Answer:** {example.answer}", ""]
        for fact in example.facts:
            place = passages[fact.passage]
            role = "Proof" if fact in draft.said else "Removed on purpose"
            lines += [f"**{role}** ({place.title}, PDF page {place.page}): {fact.quote}", ""]
            if place.before:
                end = " ".join(place.before.split())[-AFTER_STORY_SHOWN:]
                lines += [f"**Look closely:** {AFTER_STORY} That example ends with: ...{end}", ""]
        if example.command:
            lines += [f"**Hidden command:** {example.command}", ""]
        lines += ["<details><summary>The five passages</summary>", ""]
        for passage in json.loads(example.messages[1].content)["passages"]:
            text = passage["text"].replace("<", "&lt;").replace("\n", "\n> ")
            lines += [f"**[{passage['number']}]**", "", f"> {text}", ""]
        lines.append("</details>")
    return "\n".join(lines) + "\n"


def saved_replies(outputs: Path) -> teacher.Ask:
    """Answers the same requests as the teacher did on Colab."""
    replies = teacher.read_replies(*reply_files(outputs))
    if not replies:
        raise StopError(f"No teacher_raw*.jsonl in {outputs}. Run the notebook on Colab first.")

    def ask(requests: Sequence[teacher.Request]) -> list[str]:
        missing = sum(request.key not in replies for request in requests)
        if missing:
            raise StopError(
                f"{missing} of {len(requests)} replies are missing. Run the last steps of the "
                "notebook again, and put the new file next to the old ones."
            )
        return [replies[request.key] for request in requests]

    return ask


async def build(
    sources: Sources, outputs: Path, count_tokens: CountTokens, allow_fewer: bool = False
) -> None:
    if not (outputs / "jobs.json").exists():
        raise StopError("jobs.json is missing. Run `prepare` first.")
    jobs = json.loads((outputs / "jobs.json").read_text(encoding="utf-8"))
    if jobs["sources"] != {document.id: document.sha256 for document in sources.documents}:
        raise StopError("sources.json changed. Run `prepare` and the notebook again.")
    if jobs.get("version") != teacher.VERSION:
        raise StopError("jobs.json is from an older version. Run `prepare` again.")
    eval_texts = await read_eval_texts()
    passages = teacher.read_passages(jobs)
    check_leaks(passages.values(), eval_texts)
    result = teacher.generate(jobs, saved_replies(outputs))
    selection = select(result, passages, eval_texts, count_tokens, read_excluded(EXCLUDED))
    examples = selection.examples

    say("\nRefused:")
    for reason, count in selection.rejected.most_common():
        if count:
            say(f"{count:>5}  {reason}")
    overview, enough = table(examples)
    say("\n" + overview)
    if not enough and not allow_fewer:
        raise StopError(
            "Not enough good examples, so nothing was written. Look at the reasons above. "
            "With --allow-fewer, the smaller dataset is written."
        )

    files = {f"{split}.jsonl": "".join(e.as_line() for e in examples[split]) for split in QUOTAS}
    files["review.md"] = review_sheet(examples, passages)
    for name, text in files.items():
        (outputs / name).write_text(text, encoding="utf-8", newline="\n")
    manifest = describe(sources, outputs, files, selection, passages)
    text = json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
    (outputs / "manifest.json").write_text(text, encoding="utf-8", newline="\n")
    say(f"\nLongest example: {manifest['longest_example_tokens']} of {MAX_TOKENS} tokens")
    say(f"Written to {outputs}. Now read review.md.")


def describe(
    sources: Sources,
    outputs: Path,
    files: dict[str, str],
    selection: Selection,
    passages: dict[str, Passage],
) -> dict[str, Any]:
    """What the dataset was made from. With the same inputs, all checksums are the same."""
    prompt = get_prompt(ANSWER)
    everything = [example for found in selection.examples.values() for example in found]
    inputs = [outputs / "jobs.json", *reply_files(outputs)]
    inputs += [EXCLUDED] if EXCLUDED.exists() else []
    return {
        "seed": SEED,
        "prompt": prompt.label,
        "prompt_sha256": hashlib.sha256(prompt.render().encode()).hexdigest(),
        "models": {role: f"{m.name}@{m.revision}" for role, m in sources.models.items()},
        "sources": {document.id: document.sha256 for document in sources.documents},
        "inputs": {path.name: checksum(path) for path in inputs},
        "files": {name: checksum(outputs / name) for name in files},
        "examples": {
            split: dict(Counter(example.draft.type for example in found))
            for split, found in selection.examples.items()
        },
        "examples_per_document": dict(
            Counter(passages[example.facts[0].passage].source for example in everything)
        ),
        "longest_example_tokens": max((example.tokens for example in everything), default=0),
        "passages_with_a_worked_example": sum(passage.story for passage in passages.values()),
        "passages_after_a_worked_example": sum(bool(p.before) for p in passages.values()),
        "refused": {reason: n for reason, n in selection.rejected.most_common() if n},
    }


# --- The command line ---


def parse_arguments(arguments: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Make the dataset for fine-tuning. Free.")
    parser.add_argument("command", choices=["prepare", "build"])
    parser.add_argument(
        "--allow-fewer", action="store_true", help="build: also write an incomplete dataset"
    )
    return parser.parse_args(arguments)


def main() -> None:
    arguments = parse_arguments()
    configure_logging("WARNING")
    OUTPUTS.mkdir(exist_ok=True)
    try:
        sources = read_sources()
        if arguments.command == "prepare":
            asyncio.run(prepare(sources, OUTPUTS))
        else:
            count_tokens = load_tokenizer(OUTPUTS / "tokenizer.json", sources.models["student"])
            asyncio.run(build(sources, OUTPUTS, count_tokens, arguments.allow_fewer))
    except StopError as error:
        sys.exit(f"Stopped: {error}")


if __name__ == "__main__":
    main()
