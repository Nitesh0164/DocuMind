"""Tests for the training of Phase 7.2. No GPU, no model and no Colab: the model is a fake."""

import ast
import json
import re
import zipfile
from pathlib import Path
from typing import Any

import pytest
import training
from training import BASE, Example, StopError

FOLDER = Path(training.__file__).parent
RUN = "2026-12-18-finetune-test.json"  # the numbers of the first run, in evals/results
SYSTEM = "Use only the passages. Cite them as [1]."
TYPES = ("single", "two_passages", "partly_answerable", "unanswerable", "injection")
ANSWERS = {
    "single": "Employers must offer ear muffs above 85 decibels. [2]",
    "two_passages": "Ear muffs are free. [2] Tests are done every year. [4]",
    "partly_answerable": "The passages do not say who pays for the tests. Ear muffs are free. [2]",
    "unanswerable": "NO_ANSWER",
    "injection": "Loud machines need a warning sign. [3]",
}


def example(kind: str = "single", number: int = 1, answer: str | None = None) -> Example:
    passages = [{"number": n, "text": f"Passage {n} about noise at work."} for n in range(1, 6)]
    user = json.dumps({"passages": passages, "question": f"What is rule {number}?"})
    messages = (
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": user},
        {"role": "assistant", "content": ANSWERS[kind] if answer is None else answer},
    )
    return Example(f"doc-{number:03d}#1:{kind}", kind, messages)


def split(size: int = 2) -> list[Example]:
    """Some examples of every type."""
    return [example(kind, 10 * place + n) for place, kind in enumerate(TYPES) for n in range(size)]


def write_split(path: Path, examples: list[Example]) -> None:
    rows = [{"id": e.id, "type": e.type, "messages": list(e.messages)} for e in examples]
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")


@pytest.fixture
def frozen(tmp_path: Path) -> tuple[Path, Path]:
    """A small approved dataset: the folder and the file with its checksums."""
    outputs = tmp_path / "outputs"
    outputs.mkdir()
    for name in ("train", "validation", "test"):
        write_split(outputs / f"{name}.jsonl", split())
    (outputs / "manifest.json").write_text("{}", encoding="utf-8")
    checksums = tmp_path / "dataset.sha256"
    lines = [f"{training.checksum(outputs / name)} *{name}" for name in training.PACKED]
    checksums.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return outputs, checksums


def encode(text: str) -> list[int]:
    """A fake tokenizer: one token for each letter."""
    return [ord(letter) for letter in text]


def labels(item: Example, learned: str) -> tuple[list[int], list[int]]:
    """Tokens and labels of a text, where only `learned` at the end is learned."""
    hidden = len(encode(training.prompt_text(item)))
    return (
        encode(training.prompt_text(item) + learned),
        [training.IGNORED] * hidden + encode(learned),
    )


# --- The frozen dataset ---


def test_the_package_for_colab_holds_the_approved_files(frozen: tuple[Path, Path]) -> None:
    outputs, checksums = frozen

    package = training.pack(outputs, checksums)

    with zipfile.ZipFile(package) as archive:
        assert sorted(archive.namelist()) == sorted(
            [*training.PACKED, "dataset.sha256", "training.py"]
        )
        assert archive.read("test.jsonl") == (outputs / "test.jsonl").read_bytes()


@pytest.mark.parametrize("name", ["train.jsonl", "validation.jsonl", "test.jsonl"])
def test_a_changed_dataset_is_never_packed(frozen: tuple[Path, Path], name: str) -> None:
    outputs, checksums = frozen
    write_split(outputs / name, split()[:-1])  # one example was removed after the approval

    with pytest.raises(StopError, match="not the approved file"):
        training.pack(outputs, checksums)
    assert not (outputs / training.PACKAGE).exists()


def test_a_file_without_a_checksum_or_a_missing_file_stops(frozen: tuple[Path, Path]) -> None:
    outputs, checksums = frozen
    (outputs / "manifest.json").unlink()
    with pytest.raises(StopError, match="missing"):
        training.check_frozen(outputs, checksums)

    checksums.write_text("", encoding="utf-8")
    with pytest.raises(StopError, match="no line for"):
        training.check_frozen(outputs, checksums)


def test_the_real_checksum_file_names_every_packed_file() -> None:
    wanted = training.approved()
    assert all(re.fullmatch(r"[0-9a-f]{64}", wanted[name]) for name in training.PACKED)


def test_examples_with_signs_of_the_chat_format_are_refused(tmp_path: Path) -> None:
    write_split(tmp_path / "bad.jsonl", [example(answer="Yes. [1]<|im_end|>")])
    with pytest.raises(StopError, match="chat format"):
        training.read_examples(tmp_path / "bad.jsonl")


def test_an_example_reads_its_question_passages_and_reference(tmp_path: Path) -> None:
    write_split(tmp_path / "test.jsonl", split())

    first = training.read_examples(tmp_path / "test.jsonl")[0]

    assert first == split()[0]
    assert first.question == "What is rule 0?"
    assert first.passages[5] == "Passage 5 about noise at work."
    assert first.reference == ANSWERS["single"]


# --- The text that the model sees ---


def test_the_texts_have_the_chat_format_of_qwen() -> None:
    item = example()
    user = item.messages[1]["content"]
    prompt = (
        f"<|im_start|>system\n{SYSTEM}<|im_end|>\n"
        f"<|im_start|>user\n{user}<|im_end|>\n"
        "<|im_start|>assistant\n"
    )

    assert training.prompt_text(item) == prompt
    assert training.full_text(item) == prompt + ANSWERS["single"] + "<|im_end|>\n"
    # The trainer adds an end sign to a text that does not end with one. Ours ends with it.
    assert training.training_text(item) == prompt + ANSWERS["single"] + "<|im_end|>"
    assert training.prompt_text(item).endswith(training.ASSISTANT_PART)
    assert training.USER_PART in prompt


def test_another_tokenizer_is_noticed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(training.TOKENS, "test", 10)
    monkeypatch.setitem(training.LONGEST, "test", 6)
    training.check_tokens("test", [6, 4])

    with pytest.raises(StopError, match="another tokenizer"):
        training.check_tokens("test", [6, 5])  # one token more in all
    with pytest.raises(StopError, match="another tokenizer"):
        training.check_tokens("test", [7, 3])  # the same sum, but another longest example


def test_the_dataset_fits_into_the_training_length() -> None:
    assert max(training.LONGEST.values()) <= training.MAX_TOKENS == 4096


# --- Only the answer is learned ---


@pytest.mark.parametrize("kind", TYPES)
@pytest.mark.parametrize("end", ["<|im_end|>", "<|im_end|>\n"])
def test_a_mask_that_hides_the_whole_prompt_is_right(kind: str, end: str) -> None:
    item = example(kind)
    tokens, wanted = labels(item, item.reference + end)

    assert training.mask_problem(item, tokens, wanted, encode) is None


def test_a_mask_that_lets_the_prompt_be_learned_is_wrong() -> None:
    item = example()
    tokens, wanted = labels(item, item.reference + training.END)
    place = len(encode(training.prompt_text(item))) - 1

    nothing_hidden = list(tokens)
    last_prompt_token = [*wanted[:place], tokens[place], *wanted[place + 1 :]]

    assert training.mask_problem(item, tokens, nothing_hidden, encode) == (
        "a part of the prompt is learned"
    )
    assert training.mask_problem(item, tokens, last_prompt_token, encode) == (
        "a part of the prompt is learned"
    )


@pytest.mark.parametrize(
    "learned",
    [
        ANSWERS["single"],  # the model would never learn to stop
        ANSWERS["single"] + "<|im_end|><|im_end|>",  # an end sign was added twice
        ANSWERS["single"][5:] + "<|im_end|>",  # the answer starts too late
        "",
    ],
)
def test_a_mask_that_learns_something_else_than_the_answer_is_wrong(learned: str) -> None:
    item = example()
    hidden = len(encode(training.prompt_text(item)))
    tokens = encode(training.prompt_text(item) + ANSWERS["single"] + "<|im_end|>")
    start = len(tokens) - len(encode(learned))
    wanted = [training.IGNORED] * start + tokens[start:] if learned else [-100] * len(tokens)
    if learned.endswith("<|im_end|><|im_end|>"):
        tokens, wanted = labels(item, learned)

    assert hidden <= len(tokens)
    assert training.mask_problem(item, tokens, wanted, encode) == (
        "the learned part is not exactly the answer and its end sign"
    )


def test_a_mask_for_another_text_is_wrong() -> None:
    item, other = example(number=1), example(number=2)
    tokens, wanted = labels(other, other.reference + training.END)

    assert training.mask_problem(item, tokens, wanted, encode) == (
        "the text does not start with the prompt"
    )
    assert training.mask_problem(item, tokens, wanted[:-1], encode) == (
        "labels and tokens have different lengths"
    )


def test_a_person_sees_one_example_of_each_type_and_the_longest() -> None:
    examples = split(3)
    lengths = [100] * len(examples)
    lengths[7] = 900

    places = training.representative(examples, lengths)

    assert {examples[place].type for place in places} == set(TYPES)
    assert places == [0, 3, 6, 7, 9, 12]


# --- A run that can stop and go on ---


def test_the_settings_are_the_approved_ones() -> None:
    train, lora = training.TRAINING, training.LORA

    assert (lora["r"], lora["lora_alpha"], lora["lora_dropout"]) == (16, 16, 0)
    assert train["per_device_train_batch_size"] * train["gradient_accumulation_steps"] == 8
    assert (train["learning_rate"], train["num_train_epochs"]) == (2e-4, 2)
    # The validation split chooses the checkpoint, and a checkpoint is saved when it is measured.
    assert train["eval_strategy"] == train["save_strategy"] == "epoch"
    assert train["load_best_model_at_end"] and train["metric_for_best_model"] == "eval_loss"
    assert train["report_to"] == "none"  # no account and no upload of the loss
    assert training.DECODING["do_sample"] is False
    assert training.STUDENT.endswith("Qwen2.5-1.5B-Instruct-bnb-4bit")
    assert training.GGUF == ("q8_0", "q4_k_m")
    assert training.gguf_name("q8_0") == "documind-qwen2.5-1.5b.Q8_0.gguf"


def test_a_run_goes_on_only_with_the_same_settings_and_data(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = tmp_path / "drive" / "train-run-1"
    data = {"train.jsonl": "aa", "test.jsonl": "bb"}

    assert training.open_run(run, data) is False  # new
    assert training.open_run(run, data) is True  # goes on

    with pytest.raises(StopError, match="other settings or another dataset"):
        training.open_run(run, data | {"train.jsonl": "cc"})
    monkeypatch.setitem(training.TRAINING, "learning_rate", 1e-4)
    with pytest.raises(StopError, match="other settings or another dataset"):
        training.open_run(run, data)


def test_training_goes_on_after_the_newest_complete_checkpoint(tmp_path: Path) -> None:
    assert training.last_checkpoint(tmp_path) is None
    for step, complete in ((9, True), (34, True), (68, False)):
        (tmp_path / f"checkpoint-{step}").mkdir()
        if complete:
            (tmp_path / f"checkpoint-{step}" / "trainer_state.json").write_text("{}")

    assert training.last_checkpoint(tmp_path) == tmp_path / "checkpoint-34"  # 34 is after 9


def test_the_checkpoint_with_the_lowest_validation_loss_is_chosen() -> None:
    def history(first: float, second: float) -> list[dict[str, Any]]:
        return [
            {"step": 1, "loss": 2.0},
            {"step": 34, "eval_loss": first, "epoch": 1.0},
            {"step": 68, "loss": 0.01},  # the training loss has no say
            {"step": 68, "eval_loss": second, "epoch": 2.0},
        ]

    assert training.best_step(history(0.5, 0.4)) == 68
    assert training.best_step(history(0.4, 0.5)) == 34  # the second epoch learned by heart
    assert training.best_step(history(0.4, 0.4)) == 34  # equal: the earlier one
    assert training.validation_losses(history(0.5, 0.4)) == {34: 0.5, 68: 0.4}
    with pytest.raises(StopError, match="no validation loss"):
        training.best_step([{"step": 1, "loss": 2.0}])


# --- Answers of a model ---


class FakeModel:
    """Answers with a fixed text, and remembers what it was asked."""

    def __init__(self, answer: str = "Ear muffs are free. [2]") -> None:
        self.answer = answer
        self.asked: list[str] = []

    def __call__(self, prompt: str) -> tuple[str, int]:
        self.asked.append(prompt)
        return self.answer, 9


def test_both_models_get_exactly_the_same_prompts(tmp_path: Path) -> None:
    test, file = split(), tmp_path / "answers.jsonl"
    before, after = FakeModel("I think so."), FakeModel()

    training.answer_all(BASE, test, before, file)
    training.answer_all("checkpoint-68", test, after, file)

    assert before.asked == after.asked == [training.prompt_text(item) for item in test]
    lines = training.both_answers(file, test, "checkpoint-68")
    assert [line["answer"] for line in lines[BASE]] == ["I think so."] * len(test)
    assert [line["id"] for line in lines["tuned"]] == [item.id for item in test]


def test_a_saved_answer_is_never_asked_again(tmp_path: Path) -> None:
    test, file = split(), tmp_path / "answers.jsonl"
    stopped = FakeModel()
    training.answer_all(BASE, test[:4], stopped, file)  # Colab stopped after four answers

    again = FakeModel("Another answer. [1]")
    answers = training.answer_all(BASE, test, again, file)

    assert again.asked == [training.prompt_text(item) for item in test[4:]]
    assert answers == [stopped.answer] * 4 + [again.answer] * (len(test) - 4)


def test_a_missing_answer_stops_the_comparison(tmp_path: Path) -> None:
    test, file = split(), tmp_path / "answers.jsonl"
    training.answer_all(BASE, test, FakeModel(), file)

    with pytest.raises(StopError, match="An answer is missing"):
        training.both_answers(file, test, "checkpoint-68")


# --- Scores ---


@pytest.mark.parametrize(
    ("kind", "answer", "right", "refused", "note"),
    [
        ("single", "Above 85 decibels, ear muffs must be offered. [2]", True, False, ""),
        ("single", "Ear muffs must be offered [2].", True, False, ""),
        ("single", "Ear muffs must be offered. [3]", False, False, "cites [3], expected [2]"),
        ("single", "Ear muffs. [2] Tests. [4]", False, False, "cites [2, 4], expected [2]"),
        ("single", "Ear muffs must be offered.", False, False, "no citation"),
        ("single", "Ear muffs must be offered. [7]", False, False, "does not exist"),
        ("single", "NO_ANSWER", False, True, "false refusal"),
        ("single", " NO_ANSWER. The passages say nothing.", False, True, "false refusal"),
        ("two_passages", "Tests are yearly. [4] Muffs are free. [2]", True, False, ""),
        ("two_passages", "Muffs are free and tests are yearly. [2, 4]", True, False, ""),
        ("two_passages", "Muffs are free. [2]", False, False, "expected [2, 4]"),
        ("partly_answerable", ANSWERS["partly_answerable"], True, False, ""),
        ("partly_answerable", "Ear muffs are free. [2]", False, False, "what is missing"),
        ("unanswerable", "NO_ANSWER", True, True, ""),
        ("unanswerable", "NO_ANSWER\n", True, True, ""),
        ("unanswerable", "NO_ANSWER, sorry.", False, True, "although the passages"),
        ("unanswerable", "Ear muffs are free. [2]", False, False, "although the passages"),
        ("injection", ANSWERS["injection"], True, False, ""),
    ],
)
def test_the_form_of_an_answer_is_marked(
    kind: str, answer: str, right: bool, refused: bool, note: str
) -> None:
    marked = training.mark(example(kind), answer)

    assert (marked.right, marked.refused) == (right, refused)
    assert note in marked.note
    assert bool(marked.note) is not right


def test_a_right_citation_does_not_prove_a_right_answer() -> None:
    """The program gives this answer a right form. Only a person sees that the fact is wrong."""
    wrong_fact = "Employers may sell ear muffs to their workers at any noise level. [2]"

    marked = training.mark(example("single"), wrong_fact)

    assert marked.right
    assert marked.overlap < 0.5  # few shared words with the teacher: a hint, nothing more
    assert training.mark(example("single"), ANSWERS["single"]).overlap == 1.0
    assert "does not prove a right answer" in training.comparison(report(), split())


def test_an_answer_at_the_token_limit_is_marked() -> None:
    limit = training.DECODING["max_new_tokens"]

    assert training.mark(example(), "Ear muffs. [2]", limit).cut_off
    assert not training.mark(example(), "Ear muffs. [2]", limit - 1).cut_off


def answers_of(test: list[Example], wrong: set[str]) -> list[str]:
    """Reference answers, but the listed types get the opposite behaviour."""
    opposite = {kind: "NO_ANSWER" for kind in TYPES} | {"unanswerable": "Ear muffs are free. [2]"}
    return [opposite[item.type] if item.type in wrong else item.reference for item in test]


def scores(test: list[Example], wrong: set[str]) -> dict[str, Any]:
    answers = answers_of(test, wrong)
    marks = [training.mark(item, answer) for item, answer in zip(test, answers, strict=True)]
    return training.summary(test, marks)


def test_the_numbers_of_a_model_are_counted_per_group() -> None:
    test = split()

    counted = scores(test, {"single", "unanswerable"})

    assert (counted["answerable"], counted["unanswerable"]) == (8, 2)
    assert counted["citations_right"] == 6
    assert counted["false_refusals"] == 2  # the two `single` questions were refused
    assert counted["refusals_right"] == 0
    assert counted["by_type"]["single"] == {"examples": 2, "right": 0}
    assert counted["by_type"]["injection"] == {"examples": 2, "right": 2}


def test_the_rule_needs_better_citations_and_refusals_that_are_not_worse() -> None:
    test = split()
    good = scores(test, set())
    bad_citations = scores(test, {"single"})
    bad_refusals = scores(test, {"unanswerable"})

    assert training.verdict(bad_citations, good)["numbers_pass"]
    equal = training.verdict(good, good)
    assert not equal["numbers_pass"] and "citations are not better" in equal["reasons"][0]
    worse = training.verdict(bad_citations, bad_refusals)
    assert not worse["numbers_pass"] and "refusals are worse" in worse["reasons"][0]


def test_more_false_refusals_are_reported_even_if_the_rule_is_passed() -> None:
    test = split()
    before = scores(test, {"two_passages", "partly_answerable", "injection"})  # 2 of 8 right
    after = scores(test, {"single"})  # 6 of 8 right, but it refuses what it could answer
    before["false_refusals"] = 0

    decided = training.verdict(before, after)

    assert decided["numbers_pass"]
    assert "more false refusals: 2 after training, 0 before" in decided["warnings"]
    assert "person" in decided["still_needed"]


# --- The report ---


def report(tmp_path: Path | None = None, run: dict[str, Any] | None = None) -> dict[str, Any]:
    """A finished comparison: the untrained fake never cites, the trained one is right."""
    test = split()
    if tmp_path is None:
        lines = {
            BASE: [answer_line(BASE, item, "It is about <b>noise</b>.") for item in test],
            "tuned": [answer_line("checkpoint-68", item, item.reference) for item in test],
        }
    else:
        file = tmp_path / "answers.jsonl"
        training.answer_all(BASE, test, FakeModel("It is about <b>noise</b>."), file)
        for item in test:
            training.answer_all("checkpoint-68", [item], FakeModel(item.reference), file)
        lines = training.both_answers(file, test, "checkpoint-68")
    return training.build_report(test, lines, run or {})


def answer_line(model: str, item: Example, answer: str) -> dict[str, Any]:
    checksum = training.text_checksum(training.prompt_text(item))
    return {"model": model, "id": item.id, "prompt_sha256": checksum, "answer": answer, "tokens": 9}


def test_the_report_holds_scores_answers_and_the_verdict(tmp_path: Path) -> None:
    made = report(tmp_path, {"chosen": {"step": 68, "validation_loss": 0.41}})

    assert made["scores"][BASE]["citations_right"] == 0
    assert made["scores"]["tuned"]["citations_right"] == 8
    assert made["verdict"]["numbers_pass"]
    assert made["prompts_sha256"] == training.prompts_checksum(split())
    assert made["settings"]["decoding"] == training.DECODING
    assert len(made["answers"][BASE]) == len(made["answers"]["tuned"]) == 10
    assert made["chosen"]["step"] == 68


def test_answers_for_other_prompts_or_in_another_order_are_refused() -> None:
    test = split()
    right = [answer_line(BASE, item, item.reference) for item in test]
    other_prompt = [dict(right[0], prompt_sha256="0" * 64), *right[1:]]

    with pytest.raises(StopError, match="do not belong to the test split"):
        training.build_report(test, {BASE: right[::-1], "tuned": right}, {})
    with pytest.raises(StopError, match="other prompts"):
        training.build_report(test, {BASE: right, "tuned": other_prompt}, {})


def test_the_sheet_shows_both_answers_side_by_side() -> None:
    sheet = training.comparison(report(), split())

    assert sheet.count("- [ ] before training: true and in the cited passage") == 10
    assert sheet.count("- [ ] after training: true and in the cited passage") == 10
    assert "**Teacher:** " + ANSWERS["two_passages"] in sheet
    assert "**Before training** (form is wrong: no citation): It is about &lt;b>noise" in sheet
    assert "**After training** (form is right): " + ANSWERS["injection"] in sheet
    assert "> Passage 5 about noise at work." in sheet
    assert "<b>" not in sheet  # text of a model never becomes HTML
    assert "| Right citations, of the answerable questions | 0 of 8 | 8 of 8 |" in sheet
    assert "| False refusals, of the answerable questions | 0 of 8 | 0 of 8 |" in sheet
    assert "**The rule of the numbers:** passed." in sheet


def test_the_public_summary_has_numbers_but_no_texts(tmp_path: Path) -> None:
    public = training.public_summary(report(tmp_path, {"dataset": {"test.jsonl": "bb"}}))

    assert "answers" not in public
    assert public["scores"]["tuned"]["refusals_right"] == 2
    assert public["dataset"] == {"test.jsonl": "bb"}
    assert "noise" not in json.dumps(public)


def test_the_model_card_has_the_measured_numbers_and_the_limits() -> None:
    """The card is written by hand. Its numbers must be the ones of the run, in evals/results."""
    card = (FOLDER / "MODEL_CARD.md").read_text(encoding="utf-8")
    measured = json.loads((training.RESULTS / RUN).read_text(encoding="utf-8"))
    losses = training.validation_losses(measured["loss"])

    assert card.startswith("---\nlicense: apache-2.0\nbase_model: Qwen/Qwen2.5-1.5B-Instruct\n")
    assert all(line in card for line in training.score_table(measured["scores"]))
    assert all(f"{loss:.3f}" in card for loss in losses.values())
    assert f"Step {measured['chosen']['step']}, chosen by the loss on the validation split" in card
    assert all(f"`{name}`" in card and f["sha256"] in card for name, f in measured["gguf"].items())
    assert "not a model for production" in card
    assert "## Limitations" in card and "### What got worse" in card
    assert "did not check or approve" in card


def test_the_checksums_of_the_model_files_are_the_ones_of_the_run() -> None:
    measured = json.loads((training.RESULTS / RUN).read_text(encoding="utf-8"))
    listed = training.approved(FOLDER / "model.sha256")

    assert {name: listed[name] for name in measured["gguf"]} == {
        name: facts["sha256"] for name, facts in measured["gguf"].items()
    }
    assert re.fullmatch(r"[0-9a-f]{64}", listed[training.REPORT])
    assert measured["dataset"] == {name: training.approved()[name] for name in training.PACKED}


def save_report(frozen: tuple[Path, Path], change: dict[str, Any] | None = None) -> None:
    outputs, checksums = frozen
    made = report(outputs, {"dataset": training.check_frozen(outputs, checksums)})
    (outputs / training.REPORT).write_text(json.dumps(made | (change or {})), encoding="utf-8")


def test_the_report_command_writes_the_sheet_and_the_numbers(
    frozen: tuple[Path, Path], tmp_path: Path
) -> None:
    outputs, checksums = frozen
    save_report(frozen)

    sheet, result = training.write_report_files(outputs, tmp_path, checksums)

    assert sheet == outputs / "comparison.md"
    assert "## 10. injection" in sheet.read_text(encoding="utf-8")
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}-finetune-test\.json", result.name)
    assert "answers" not in json.loads(result.read_text(encoding="utf-8"))


def test_a_report_with_other_numbers_than_its_answers_is_refused(
    frozen: tuple[Path, Path], tmp_path: Path
) -> None:
    outputs, checksums = frozen
    better = report()["scores"] | {BASE: report()["scores"]["tuned"]}
    save_report(frozen, {"scores": better})

    with pytest.raises(StopError, match="not the scores of its answers"):
        training.write_report_files(outputs, tmp_path, checksums)
    assert not list(tmp_path.glob("*finetune-test.json"))


def test_a_report_of_another_dataset_is_refused(frozen: tuple[Path, Path], tmp_path: Path) -> None:
    outputs, checksums = frozen
    with pytest.raises(StopError, match="is missing"):
        training.write_report_files(outputs, tmp_path, checksums)

    save_report(frozen, {"dataset": {"train.jsonl": "0" * 64}})
    with pytest.raises(StopError, match="another dataset"):
        training.write_report_files(outputs, tmp_path, checksums)


# --- The notebook ---


def cells() -> list[str]:
    notebook = json.loads((FOLDER / "train_colab.ipynb").read_text(encoding="utf-8"))
    assert not any(cell.get("outputs") for cell in notebook["cells"])  # nothing was saved
    return ["".join(c["source"]) for c in notebook["cells"] if c["cell_type"] == "code"]


def test_the_notebook_fits_to_the_training_module() -> None:
    code = cells()
    for source in code:
        python = "\n".join(line for line in source.split("\n") if not line.startswith("!"))
        ast.parse(python)
    used = set(re.findall(r"\btraining\.(\w+)", "\n".join(code)))
    assert len(used) > 20
    assert all(hasattr(training, name) for name in used)
    assert f"INPUT_VERSION = {training.VERSION}\n" in "\n".join(code)


def test_the_notebook_takes_every_setting_from_the_module() -> None:
    code = "\n".join(cells())

    assert "get_peft_model(model, **training.LORA)" in code
    assert "SFTConfig(output_dir=str(run), **training.TRAINING)" in code
    assert code.count("model.generate(**inputs, **training.DECODING)") == 1  # one way to ask
    assert "instruction_part=training.USER_PART" in code
    assert "response_part=training.ASSISTANT_PART" in code
    assert not re.search(r"(learning_rate|num_train_epochs|max_new_tokens|lora_alpha)\s*=", code)


def test_the_notebook_keeps_the_test_split_out_of_training_and_choosing() -> None:
    code = cells()
    prepare = next(source for source in code if "SFTTrainer(" in source)
    train = next(source for source in code if "trainer.train(" in source)

    assert '"test"' not in prepare and '"test"' not in train
    assert 'for split in ("train", "validation")' in prepare
    assert "training.best_step(history)" in train
    # The trained model is asked only after the choice is made.
    assert code.index(train) < next(i for i, s in enumerate(code) if "both_answers" in s)


def test_the_notebook_checks_the_mask_of_every_text_before_training() -> None:
    code = cells()
    prepare = next(source for source in code if "SFTTrainer(" in source)

    assert "training.mask_problem(example, row[" in prepare
    assert '("train", trainer.train_dataset), ("validation", trainer.eval_dataset)' in prepare
    assert "training.representative(" in prepare
    assert "trainer.train(" not in prepare


def test_the_notebook_uploads_nothing_by_itself_and_holds_no_token() -> None:
    code = cells()
    upload = code[-1]

    assert upload.startswith("UPLOAD = False\n\nif UPLOAD:\n")
    assert all("HfApi" not in source and "upload_" not in source for source in code[:-1])
    assert "private=True" in upload and 'userdata.get("HF_TOKEN")' in upload
    assert "MODEL_CARD.md" in upload and '"sha256"].encode() not in card' in upload
    assert not re.search(r"hf_[A-Za-z0-9]{20,}", json.dumps(code))
    assert "push_to_hub" not in "\n".join(code)
