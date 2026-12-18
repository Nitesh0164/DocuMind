"""Trains the small model and compares it with the untrained one (Phase 7.2).

Run it from the repository root:

    uv --directory backend run python ../finetune/training.py pack
    (then run train_colab.ipynb on Google Colab)
    uv --directory backend run python ../finetune/training.py report

"pack" checks that the dataset is the approved one and writes the file for Colab.
"report" reads the results of Colab and writes the sheet for a person to review.

This file imports no GPU library. The notebook loads the model and calls the functions here, so
every setting and every rule is in Git and has a test. It costs nothing, and it calls no API.
"""

import argparse
import hashlib
import json
import re
import sys
import zipfile
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

VERSION = 1  # of the input file for Colab. The notebook refuses another one.

HERE = Path(__file__).resolve().parent
OUTPUTS = HERE / "outputs"
CHECKSUMS = HERE / "dataset.sha256"
RESULTS = HERE.parent / "evals" / "results"
PACKAGE = "train_input.zip"
REPORT = "training_report.json"
PACKED = ("train.jsonl", "validation.jsonl", "test.jsonl", "manifest.json")

# The model of the plan is Qwen/Qwen2.5-1.5B-Instruct. This is the same model, already in 4-bit.
STUDENT = "unsloth/Qwen2.5-1.5B-Instruct-bnb-4bit"
STUDENT_REVISION = "d2f2dd02b071701d5100a04a7a49d6fb0bd305b7"
MAX_TOKENS = 4096
# Counted with the tokenizer that built the dataset. Another tokenizer or chat format changes them.
TOKENS = {"train": 728681, "validation": 82742, "test": 115867}
LONGEST = {"train": 3307, "validation": 3154, "test": 3171}

# The small extra weights (LoRA) that are trained. All other weights stay as they are.
LORA: dict[str, Any] = {
    "r": 16,  # the size of each extra matrix
    "lora_alpha": 16,  # the extra weights count alpha / r = 1 times
    "lora_dropout": 0,
    "bias": "none",
    "target_modules": [
        "q_proj",
        "k_proj",
        "v_proj",
        "o_proj",
        "gate_proj",
        "up_proj",
        "down_proj",
    ],
    "use_gradient_checkpointing": "unsloth",  # less memory for long texts
    "random_state": 3407,
    "use_rslora": False,
    "loftq_config": None,
}
TRAINING: dict[str, Any] = {
    "num_train_epochs": 2,
    "per_device_train_batch_size": 1,  # one long example fills the memory of a T4
    "gradient_accumulation_steps": 8,  # so one step still learns from 8 examples
    "learning_rate": 2e-4,
    "warmup_steps": 5,
    "lr_scheduler_type": "linear",
    "weight_decay": 0.01,
    "optim": "adamw_8bit",
    "seed": 3407,
    "logging_steps": 1,
    "eval_strategy": "epoch",  # the validation loss after each epoch
    "save_strategy": "epoch",  # and a checkpoint, to go on after a stop
    "per_device_eval_batch_size": 1,
    "load_best_model_at_end": True,  # the epoch with the lowest validation loss wins
    "metric_for_best_model": "eval_loss",
    "greater_is_better": False,
    "report_to": "none",
}
# Both models answer with these settings: always the most likely word, so nothing is random.
DECODING: dict[str, Any] = {
    "max_new_tokens": 256,  # the longest answer of the dataset has 72
    "do_sample": False,
    "repetition_penalty": 1.0,
    "temperature": None,
    "top_p": None,
    "top_k": None,
    "use_cache": True,
}
GGUF = ("q8_0", "q4_k_m")  # the default and the smaller one, if the laptop is too slow


def gguf_name(method: str) -> str:
    return f"documind-qwen2.5-1.5b.{method.upper()}.gguf"


# The chat format of Qwen. Unsloth needs these to find the part that is learned.
USER_PART = "<|im_start|>user\n"
ASSISTANT_PART = "<|im_start|>assistant\n"
END = "<|im_end|>"
IGNORED = -100  # a label with this number is not learned

NO_ANSWER = "NO_ANSWER"
MISSING = "The passages do not say"  # how the answer starts if a part is missing
BASE = "base"
UNANSWERABLE, PARTLY = "unanswerable", "partly_answerable"
_CITATION = re.compile(r"\[(\d{1,3}(?:\s*,\s*\d{1,3})*)\]")  # [1] or [1, 3], as in the app
_WORD = re.compile(r"[a-z0-9]+")

Messages = Sequence[Mapping[str, str]]
Ask = Callable[[str], tuple[str, int]]  # the text of a prompt in, the answer and its tokens out


class StopError(Exception):
    """Something is wrong, and going on would give a wrong result. The message says what to do."""


def say(line: str = "") -> None:
    sys.stdout.write(line + "\n")
    sys.stdout.flush()


def checksum(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for block in iter(lambda: file.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def text_checksum(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# --- The frozen dataset ---


@dataclass(frozen=True)
class Example:
    id: str
    type: str
    messages: tuple[dict[str, str], ...]  # system, user, assistant

    @property
    def reference(self) -> str:
        """The answer of the teacher."""
        return self.messages[-1]["content"]

    @property
    def question(self) -> str:
        return str(json.loads(self.messages[1]["content"])["question"])

    @property
    def passages(self) -> dict[int, str]:
        shown = json.loads(self.messages[1]["content"])["passages"]
        return {int(passage["number"]): str(passage["text"]) for passage in shown}


def read_examples(path: Path) -> list[Example]:
    examples = []
    for line in path.read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        roles = [message["role"] for message in row["messages"]]
        if roles != ["system", "user", "assistant"]:
            raise StopError(f"{row['id']} in {path.name} is not system, user, assistant.")
        if any("<|im_" in message["content"] for message in row["messages"]):
            raise StopError(f"{row['id']} in {path.name} contains a sign of the chat format.")
        examples.append(Example(row["id"], row["type"], tuple(row["messages"])))
    return examples


def approved(path: Path = CHECKSUMS) -> dict[str, str]:
    """The checksums of the approved dataset: {"train.jsonl": "b07f..."}."""
    lines = [line.split() for line in path.read_text(encoding="utf-8").splitlines() if line]
    return {name.lstrip("*"): digest for digest, name in lines}


def check_frozen(folder: Path, checksums: Path = CHECKSUMS) -> dict[str, str]:
    """Stop if a file is not the approved one. Returns the checksums of the files we use."""
    wanted = approved(checksums)
    for name in PACKED:
        if name not in wanted:
            raise StopError(f"{checksums.name} has no line for {name}.")
        if not (folder / name).exists():
            raise StopError(f"{folder / name} is missing.")
        if checksum(folder / name) != wanted[name]:
            raise StopError(f"{name} is not the approved file. Do not train with it.")
    return {name: wanted[name] for name in PACKED}


def pack(outputs: Path = OUTPUTS, checksums: Path = CHECKSUMS) -> Path:
    """Write the one file that Colab needs: the dataset, its checksums and this module."""
    check_frozen(outputs, checksums)
    package = outputs / PACKAGE
    with zipfile.ZipFile(package, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in PACKED:
            archive.write(outputs / name, name)
        archive.write(checksums, checksums.name)
        archive.write(Path(__file__), "training.py")
    return package


# --- The text that the model sees ---


def chat_text(messages: Messages) -> str:
    """Messages in the chat format of Qwen. The notebook checks that the tokenizer agrees."""
    return "".join(f"<|im_start|>{m['role']}\n{m['content']}{END}\n" for m in messages)


def prompt_text(example: Example) -> str:
    """Everything before the answer. Both models get exactly this text."""
    return chat_text(example.messages[:-1]) + ASSISTANT_PART


def full_text(example: Example) -> str:
    """The prompt and the answer of the teacher: one training text."""
    return chat_text(example.messages)


def training_text(example: Example) -> str:
    """What the trainer gets. Without the last line break the text ends with the end sign, so
    the trainer does not add a second one."""
    return full_text(example).removesuffix("\n")


def prompts_checksum(examples: Iterable[Example]) -> str:
    return text_checksum("\n".join(text_checksum(prompt_text(e)) for e in examples))


def check_tokens(split: str, counts: Sequence[int]) -> None:
    """The tokenizer on Colab must count like the one that built the dataset."""
    if sum(counts) != TOKENS[split] or max(counts) != LONGEST[split]:
        raise StopError(
            f"{split} has {sum(counts)} tokens and its longest example has {max(counts)}. "
            f"It must be {TOKENS[split]} and {LONGEST[split]}. This is another tokenizer or "
            "another chat format than the dataset was built with."
        )
    if max(counts) > MAX_TOKENS:
        raise StopError(f"An example of {split} is longer than {MAX_TOKENS} tokens.")


def mask_problem(
    example: Example,
    input_ids: Sequence[int],
    labels: Sequence[int],
    encode: Callable[[str], Sequence[int]],
) -> str | None:
    """Is only the answer learned? Returns what is wrong, or None.

    A label of -100 means "not learned". Right is: the whole prompt has -100, and after it the
    labels are the tokens of the answer and of the sign that ends it.
    """
    if len(input_ids) != len(labels):
        return "labels and tokens have different lengths"
    prompt = list(encode(prompt_text(example)))
    if list(input_ids[: len(prompt)]) != prompt:
        return "the text does not start with the prompt"
    if any(label != IGNORED for label in labels[: len(prompt)]):
        return "a part of the prompt is learned"
    learned = list(labels[len(prompt) :])
    ends = (example.reference + END, example.reference + END + "\n")
    if learned not in [list(encode(end)) for end in ends]:
        return "the learned part is not exactly the answer and its end sign"
    return None


def representative(examples: Sequence[Example], lengths: Sequence[int]) -> list[int]:
    """The places of the examples that a person looks at: one of each type, and the longest."""
    first = {example.type: place for place, example in reversed(list(enumerate(examples)))}
    longest = max(range(len(examples)), key=lambda place: lengths[place])
    return sorted({*first.values(), longest})


# --- A run that can stop and go on ---


def settings() -> dict[str, Any]:
    return {
        "version": VERSION,
        "student": f"{STUDENT}@{STUDENT_REVISION}",
        "max_tokens": MAX_TOKENS,
        "lora": LORA,
        "training": TRAINING,
        "decoding": DECODING,
    }


def open_run(folder: Path, dataset: Mapping[str, str]) -> bool:
    """Start a run in this folder, or go on with it. Returns True if it existed.

    A run that goes on with other settings or other data would mix two experiments.
    """
    now = {"settings": settings(), "dataset": dict(dataset)}
    file = folder / "run.json"
    if not file.exists():
        folder.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps(now, indent=2), encoding="utf-8")
        return False
    if json.loads(file.read_text(encoding="utf-8")) != now:
        raise StopError(
            f"{folder} holds a run with other settings or another dataset. "
            "Rename that folder in Google Drive, and run this cell again."
        )
    return True


def last_checkpoint(folder: Path) -> Path | None:
    """The newest checkpoint that was saved completely, or None."""
    done = [path for path in folder.glob("checkpoint-*") if (path / "trainer_state.json").exists()]
    return max(done, key=lambda path: int(path.name.split("-")[1]), default=None)


def validation_losses(history: Iterable[Mapping[str, Any]]) -> dict[int, float]:
    """From the log of the trainer: {step: validation loss}."""
    return {int(e["step"]): float(e["eval_loss"]) for e in history if "eval_loss" in e}


def best_step(history: Iterable[Mapping[str, Any]]) -> int:
    """The checkpoint with the lowest validation loss. The earlier one wins if two are equal.

    Only the validation split decides. The test split is not used before this choice is made.
    """
    losses = validation_losses(history)
    if not losses:
        raise StopError("The trainer measured no validation loss.")
    return min(losses, key=lambda step: (losses[step], step))


# --- Answers of a model ---


def read_answers(path: Path) -> dict[tuple[str, str], dict[str, Any]]:
    """Saved answers: {(model, id of the example): line}."""
    if not path.exists():
        return {}
    lines = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    return {(line["model"], line["id"]): line for line in lines}


def answer_all(model: str, examples: Sequence[Example], ask: Ask, path: Path) -> list[str]:
    """Let one model answer all examples. Every answer is saved at once, and never asked twice."""
    saved = read_answers(path)
    answers = []
    for number, example in enumerate(examples, start=1):
        prompt = prompt_text(example)
        line = saved.get((model, example.id))
        if line is None or line["prompt_sha256"] != text_checksum(prompt):
            text, tokens = ask(prompt)
            line = {
                "model": model,
                "id": example.id,
                "prompt_sha256": text_checksum(prompt),
                "answer": text,
                "tokens": tokens,
            }
            with path.open("a", encoding="utf-8", newline="\n") as file:
                file.write(json.dumps(line, ensure_ascii=False) + "\n")
            say(f"{model} {number}/{len(examples)} {example.type}: {text[:90]!r}")
        answers.append(str(line["answer"]))
    return answers


# --- Scores ---


def cited(answer: str) -> list[int]:
    """The numbers in [1] or [1, 3], each one once."""
    numbers = [int(n) for match in _CITATION.finditer(answer) for n in match[1].split(",")]
    return list(dict.fromkeys(numbers))


def words(text: str) -> list[str]:
    return _WORD.findall(_CITATION.sub(" ", text).lower())


def overlap(answer: str, reference: str) -> float:
    """How many words two answers share (F1, from 0 to 1). A hint, not a proof of a right answer."""
    said, wanted = Counter(words(answer)), Counter(words(reference))
    shared = sum((said & wanted).values())
    if not shared:
        return 0.0
    precision, recall = shared / sum(said.values()), shared / sum(wanted.values())
    return 2 * precision * recall / (precision + recall)


@dataclass(frozen=True)
class Marks:
    """What a program can see in one answer. It cannot see if the facts are right."""

    right: bool  # the form is right: the citations, or the refusal
    refused: bool  # the app would show "no answer"
    cited: tuple[int, ...]
    expected: tuple[int, ...]
    overlap: float
    cut_off: bool  # the answer reached the limit of new tokens
    note: str  # for a person: what is wrong


def mark(example: Example, answer: str, tokens: int | None = None) -> Marks:
    text = answer.strip()
    numbers = tuple(cited(text))
    expected = tuple(sorted(cited(example.reference)))
    refused = text.startswith(NO_ANSWER)
    cut_off = tokens is not None and tokens >= DECODING["max_new_tokens"]
    if example.type == UNANSWERABLE:
        right = text == NO_ANSWER
        note = "" if right else "answers, although the passages do not have the answer"
    elif refused:
        right, note = False, "false refusal: the passages have the answer"
    elif not numbers:
        right, note = False, "no citation"
    elif any(number not in example.passages for number in numbers):
        right, note = False, "cites a passage that does not exist"
    elif tuple(sorted(numbers)) != expected:
        right, note = False, f"cites {list(numbers)}, expected {list(expected)}"
    elif example.type == PARTLY and not text.startswith(MISSING):
        right, note = False, "does not say first what is missing"
    else:
        right, note = True, ""
    shared = 0.0 if example.type == UNANSWERABLE else overlap(text, example.reference)
    return Marks(right, refused, numbers, expected, round(shared, 3), cut_off, note)


def summary(examples: Sequence[Example], marks: Sequence[Marks]) -> dict[str, Any]:
    """The numbers of one model on the test split."""
    pairs = list(zip(examples, marks, strict=True))
    answerable = [m for e, m in pairs if e.type != UNANSWERABLE]
    unanswerable = [m for e, m in pairs if e.type == UNANSWERABLE]
    by_type: dict[str, dict[str, int]] = {}
    for example, marked in pairs:
        counted = by_type.setdefault(example.type, {"examples": 0, "right": 0})
        counted["examples"] += 1
        counted["right"] += marked.right
    return {
        "answerable": len(answerable),
        "citations_right": sum(m.right for m in answerable),
        "false_refusals": sum(m.refused for m in answerable),
        "no_citation": sum(not m.cited and not m.refused for m in answerable),
        "unanswerable": len(unanswerable),
        "refusals_right": sum(m.right for m in unanswerable),
        "cut_off": sum(m.cut_off for _, m in pairs),
        "mean_word_overlap": round(sum(m.overlap for m in answerable) / len(answerable), 3)
        if answerable
        else 0.0,
        "by_type": by_type,
    }


def verdict(base: Mapping[str, Any], tuned: Mapping[str, Any]) -> dict[str, Any]:
    """The rule that was fixed before the run: better citations, and refusals not worse.

    It only judges the form of the answers. If the facts are right, only a person can say.
    """
    reasons, warnings = [], []
    if tuned["citations_right"] <= base["citations_right"]:
        reasons.append(
            f"citations are not better: {tuned['citations_right']} after training, "
            f"{base['citations_right']} before"
        )
    if tuned["refusals_right"] < base["refusals_right"]:
        reasons.append(
            f"refusals are worse: {tuned['refusals_right']} after training, "
            f"{base['refusals_right']} before"
        )
    if tuned["false_refusals"] > base["false_refusals"]:
        warnings.append(
            f"more false refusals: {tuned['false_refusals']} after training, "
            f"{base['false_refusals']} before"
        )
    if tuned["cut_off"]:
        warnings.append(f"{tuned['cut_off']} answers after training reached the token limit")
    return {
        "numbers_pass": not reasons,
        "reasons": reasons,
        "warnings": warnings,
        "still_needed": "A person reads comparison.md: are the facts right and in the passage?",
    }


# --- The report ---


def build_report(
    test: Sequence[Example],
    answers: Mapping[str, Sequence[Mapping[str, Any]]],
    run: Mapping[str, Any],
) -> dict[str, Any]:
    """All results in one object. `answers` is {"base": lines, "tuned": lines} of the test split."""
    scores: dict[str, Any] = {}
    for model in (BASE, "tuned"):
        lines = answers[model]
        if [line["id"] for line in lines] != [example.id for example in test]:
            raise StopError(f"The answers of {model} do not belong to the test split.")
        wrong = [e.id for e, a in zip(test, lines, strict=True) if _other_prompt(e, a)]
        if wrong:
            raise StopError(f"{model} answered other prompts than the test split: {wrong[:3]}")
        marks = [mark(e, a["answer"], a.get("tokens")) for e, a in zip(test, lines, strict=True)]
        scores[model] = summary(test, marks)
    return {
        "version": VERSION,
        "finished_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "settings": settings(),
        "prompts_sha256": prompts_checksum(test),
        **run,
        "scores": scores,
        "verdict": verdict(scores[BASE], scores["tuned"]),
        "answers": {model: [dict(line) for line in answers[model]] for model in (BASE, "tuned")},
    }


def _other_prompt(example: Example, line: Mapping[str, Any]) -> bool:
    return bool(line["prompt_sha256"] != text_checksum(prompt_text(example)))


def both_answers(
    path: Path, test: Sequence[Example], tuned: str
) -> dict[str, list[dict[str, Any]]]:
    """The saved answers of both models, in the order of the test split."""
    saved = read_answers(path)
    try:
        return {
            BASE: [saved[BASE, example.id] for example in test],
            "tuned": [saved[tuned, example.id] for example in test],
        }
    except KeyError as missing:
        raise StopError(f"An answer is missing: {missing}. Run the step before again.") from None


def score_table(scores: Mapping[str, Mapping[str, Any]]) -> list[str]:
    base, tuned = scores[BASE], scores["tuned"]
    rows = [
        ("Right citations, of the answerable questions", "citations_right", "answerable"),
        ("False refusals, of the answerable questions", "false_refusals", "answerable"),
        ("Answers without a citation", "no_citation", "answerable"),
        ("Right refusals, of the unanswerable questions", "refusals_right", "unanswerable"),
        ("Answers that reached the token limit", "cut_off", None),
    ]
    lines = ["| | Before training | After training |", "|---|---|---|"]
    for title, key, of in rows:
        end = f" of {base[of]}" if of else ""
        lines.append(f"| {title} | {base[key]}{end} | {tuned[key]}{end} |")
    lines.append(
        f"| Words shared with the teacher's answer (0 to 1) | {base['mean_word_overlap']} "
        f"| {tuned['mean_word_overlap']} |"
    )
    for kind in base["by_type"]:
        before, after = base["by_type"][kind], tuned["by_type"][kind]
        lines.append(
            f"| Right form: `{kind}` | {before['right']} of {before['examples']} "
            f"| {after['right']} of {after['examples']} |"
        )
    return lines


def comparison(report: Mapping[str, Any], test: Sequence[Example]) -> str:
    """For a person: both answers next to each other, with the passages."""
    decided = report["verdict"]
    lines = [
        "# Before and after training: the 40 test questions",
        "",
        "Both models got exactly the same text and the same settings. They always chose the "
        "most likely word.",
        "",
        *score_table(report["scores"]),
        "",
        f"**The rule of the numbers:** {'passed' if decided['numbers_pass'] else 'NOT passed'}."
        + "".join(f" {text}." for text in [*decided["reasons"], *decided["warnings"]]),
        "",
        "**A right citation number does not prove a right answer.** The program only sees the "
        "form. Please read each answer and its cited passage, and tick a box only if the answer "
        "is true and the passage says it. For NO_ANSWER, none of the five passages may answer.",
    ]
    answers = report["answers"]
    for number, example in enumerate(test, start=1):
        before, after = answers[BASE][number - 1], answers["tuned"][number - 1]
        lines += ["", f"## {number}. {example.type}", "", f"`{example.id}`", ""]
        lines += [f"**Question:** {example.question}", ""]
        lines += [f"**Teacher:** {example.reference}", ""]
        for title, line in (("Before training", before), ("After training", after)):
            marked = mark(example, line["answer"], line.get("tokens"))
            seen = "form is right" if marked.right else f"form is wrong: {marked.note}"
            seen += ", reached the token limit" if marked.cut_off else ""
            lines += [f"**{title}** ({seen}): {_shown(line['answer'])}", ""]
        lines += ["- [ ] before training: true and in the cited passage"]
        lines += ["- [ ] after training: true and in the cited passage", "- Notes:", ""]
        lines += ["<details><summary>The five passages</summary>", ""]
        for place, text in example.passages.items():
            lines += [f"**[{place}]**", "", "> " + _shown(text).replace("\n", "\n> "), ""]
        lines.append("</details>")
    return "\n".join(lines) + "\n"


def _shown(text: str) -> str:
    """Text of a model or a PDF inside Markdown: it must not become HTML."""
    return text.strip().replace("<", "&lt;") or "(empty)"


def public_summary(report: Mapping[str, Any]) -> dict[str, Any]:
    """What goes into evals/results: the numbers, without the texts."""
    return {key: value for key, value in report.items() if key != "answers"}


def write_report_files(
    outputs: Path = OUTPUTS, results: Path = RESULTS, checksums: Path = CHECKSUMS
) -> tuple[Path, Path]:
    """After Colab: check the report against the approved dataset, and write the review sheet."""
    file = outputs / REPORT
    if not file.exists():
        raise StopError(f"{file} is missing. Download it at the end of the notebook.")
    report = json.loads(file.read_text(encoding="utf-8"))
    if report.get("dataset") != check_frozen(outputs, checksums):
        raise StopError("The report belongs to another dataset than the approved one.")
    test = read_examples(outputs / "test.jsonl")
    again = build_report(test, report["answers"], {})
    if again["scores"] != report["scores"] or again["verdict"] != report["verdict"]:
        raise StopError("The scores in the report are not the scores of its answers.")
    sheet = outputs / "comparison.md"
    sheet.write_text(comparison(report, test), encoding="utf-8", newline="\n")
    result = results / f"{report['finished_at'][:10]}-finetune-test.json"
    result.write_text(
        json.dumps(public_summary(report), indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    return sheet, result


def main(arguments: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["pack", "report"])
    command = parser.parse_args(arguments).command
    try:
        if command == "pack":
            say(f"Upload this file to Colab: {pack()}")
        else:
            sheet, result = write_report_files()
            say(f"Read and mark this sheet: {sheet}")
            say(f"The numbers are in: {result}")
    except StopError as error:
        say(f"STOP: {error}")
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
