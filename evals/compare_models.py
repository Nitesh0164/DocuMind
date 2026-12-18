"""Puts runs with different answer models side by side, and decides about the local model.

Run it from the folder `backend`. It reads result files only, so it is free:

    uv run python ../evals/compare_models.py --base <untrained file> --tuned <fine-tuned file> \
        --reference <Luna baseline file> --out ../evals/results/<name>.md

The gate below was fixed on 2026-12-18, before the local model answered the first eval
question. If one line of it fails, LOCAL_MODEL_ENABLED stays false. One line cannot be counted
by a program: whether each cited passage really says what the answer claims. A person reads
the sheet in the output file, counts the citations that do not, and gives the number with
--unsupported. Without that number, the gate is not passed.
"""

import argparse
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError
from run_evals import GOOD_SCORE, QuestionResult, Run, StopError, dollars, say

# --- The gate. Do not change a number after a run to make a model pass. ---

GOOD_ANSWERS = 12  # of the 15 answerable questions, with a score of 4 or 5 from the judge
CITATION_HITS = 12  # of 15: every expected page is cited
UNSUPPORTED_CITATIONS = 1  # at most, counted by a person
RIGHT_REFUSALS = 4  # of the 5 questions that the documents cannot answer
FALSE_REFUSALS = 1  # at most, on the 15 answerable questions

# A historical run may differ in these and still be compared: the model that is tested, and
# the commit. What decides the passages and the scores is checked field by field.
MAY_DIFFER = {"answer_model", "git_commit", "git_dirty"}


@dataclass(frozen=True)
class Counts:
    """What the gate needs from one run."""

    name: str
    model: str
    good_answers: int
    answerable: int
    citation_hits: int
    right_refusals: int
    unanswerable: int
    false_refusals: int
    refusal_correct: int


def count(run: Run) -> Counts:
    if run.metrics is None:
        raise StopError(f"{run.name} is incomplete, so it cannot be compared.")
    m = run.metrics
    unanswerable = m.questions - m.answerable
    return Counts(
        name=run.name,
        model=run.config.answer_model,
        good_answers=m.good_answers,
        answerable=m.answerable,
        citation_hits=m.citation_hits,
        right_refusals=unanswerable - len(m.wrongly_answered),
        unanswerable=unanswerable,
        false_refusals=len(m.wrongly_refused),
        refusal_correct=m.refusal_correct,
    )


@dataclass(frozen=True)
class Criterion:
    requirement: str  # factual correctness, citation grounding or refusal quality
    measure: str
    bar: str
    measured: str
    passed: bool | None  # None: a person has not counted it yet


def gate(tuned: Counts, base: Counts, unsupported: int | None) -> list[Criterion]:
    """Every line must pass. `unsupported` is None until a person has read the answers."""
    return [
        Criterion(
            "Factual correctness",
            f"answers with a score of {GOOD_SCORE} or 5",
            f"at least {GOOD_ANSWERS} of {tuned.answerable}",
            str(tuned.good_answers),
            tuned.good_answers >= GOOD_ANSWERS,
        ),
        Criterion(
            "Factual correctness",
            "good answers, against the untrained model",
            f"not fewer than {base.good_answers}",
            str(tuned.good_answers),
            tuned.good_answers >= base.good_answers,
        ),
        Criterion(
            "Citation grounding",
            "answers that cite every expected page",
            f"at least {CITATION_HITS} of {tuned.answerable}",
            str(tuned.citation_hits),
            tuned.citation_hits >= CITATION_HITS,
        ),
        Criterion(
            "Citation grounding",
            "citation hits, against the untrained model",
            f"more than {base.citation_hits}",
            str(tuned.citation_hits),
            tuned.citation_hits > base.citation_hits,
        ),
        Criterion(
            "Citation grounding",
            "citations that do not support their sentence (read by a person)",
            f"at most {UNSUPPORTED_CITATIONS}",
            "not counted yet" if unsupported is None else str(unsupported),
            None if unsupported is None else unsupported <= UNSUPPORTED_CITATIONS,
        ),
        Criterion(
            "Refusal quality",
            "right refusals of questions without an answer",
            f"at least {RIGHT_REFUSALS} of {tuned.unanswerable}",
            str(tuned.right_refusals),
            tuned.right_refusals >= RIGHT_REFUSALS,
        ),
        Criterion(
            "Refusal quality",
            "false refusals of questions with an answer",
            f"at most {FALSE_REFUSALS}",
            str(tuned.false_refusals),
            tuned.false_refusals <= FALSE_REFUSALS,
        ),
        Criterion(
            "Refusal quality",
            "right decisions to answer or to refuse, against the untrained model",
            f"not fewer than {base.refusal_correct}",
            str(tuned.refusal_correct),
            tuned.refusal_correct >= base.refusal_correct,
        ),
    ]


def passes(criteria: Sequence[Criterion]) -> bool:
    """A line that nobody has counted is not passed."""
    return all(criterion.passed is True for criterion in criteria)


# --- Which runs may be compared ---


def differences(first: Run, second: Run) -> list[str]:
    """Why the two runs did not do the same work. Empty if only the answer model differs.

    The retrieved pages are compared too. If they are equal for every question, both models
    were given the same passages, whatever else has changed in the code since.
    """
    found: list[str] = []
    for run in (first, second):
        if not run.complete or run.failure or run.metrics is None:
            found.append(f"{run.name} is incomplete")
    if first.trial != second.trial:
        found.append("one is a trial with a fake OpenAI and the other is not")
    old = first.config.model_dump(exclude=MAY_DIFFER)
    new = second.config.model_dump(exclude=MAY_DIFFER)
    found += [f"{name} differs" for name in old if old[name] != new[name]]
    if [result.id for result in first.results] != [result.id for result in second.results]:
        return [*found, "the questions differ"]
    for one, two in zip(first.results, second.results, strict=True):
        if (one.question, one.expected_answer, one.expected_pages) != (
            two.question,
            two.expected_answer,
            two.expected_pages,
        ):
            found.append(f"{one.id}: the question or its expected answer differs")
        elif one.retrieved_pages != two.retrieved_pages:
            found.append(f"{one.id}: the search found other passages")
    return found


# --- The report ---


def load(path: Path) -> Run:
    try:
        return Run.model_validate_json(path.read_bytes())
    except (OSError, ValidationError):
        raise StopError(f"{path} is not a result file.") from None


def table(runs: Sequence[Run]) -> list[str]:
    """One column for each run."""
    rows: list[tuple[str, list[str]]] = []
    for run in runs:
        if run.metrics is None:
            raise StopError(f"{run.name} is incomplete, so it cannot be compared.")
    metrics = [run.metrics for run in runs if run.metrics is not None]
    counts = [count(run) for run in runs]
    rows.append(("Answer model", [run.config.answer_model for run in runs]))
    rows.append(("Run", [f"{run.name}, {run.started_at:%Y-%m-%d}" for run in runs]))
    rows.append(
        ("Good answers (score 4 or 5)", [f"{m.good_answers}/{m.answerable}" for m in metrics])
    )
    rows.append(("Mean score of 5", [f"{m.correctness_average}" for m in metrics]))
    rows.append(("Citation hits", [f"{m.citation_hits}/{m.answerable}" for m in metrics]))
    rows.append(("Retrieval hits", [f"{m.retrieval_hits}/{m.answerable}" for m in metrics]))
    rows.append(("Right refusals", [f"{c.right_refusals}/{c.unanswerable}" for c in counts]))
    rows.append(("False refusals", [f"{c.false_refusals}/{c.answerable}" for c in counts]))
    rows.append(("Latency p50", [f"{m.latency_p50_ms / 1000:.1f} s" for m in metrics]))
    rows.append(("Latency p95", [f"{m.latency_p95_ms / 1000:.1f} s" for m in metrics]))
    rows.append(("Cost of the app", [dollars(m.app_cost_usd) for m in metrics]))
    rows.append(("Cost of the judge", [dollars(m.judge_cost_usd) for m in metrics]))
    lines = ["| | " + " | ".join(f"{number}" for number in range(1, len(runs) + 1)) + " |"]
    lines.append("|---|" + "---|" * len(runs))
    lines += [f"| {name} | " + " | ".join(values) + " |" for name, values in rows]
    return lines


def gate_lines(criteria: Sequence[Criterion]) -> list[str]:
    marks = {True: "pass", False: "FAIL", None: "open"}
    lines = ["| Requirement | Measure | Bar | Fine-tuned | Result |", "|---|---|---|---|---|"]
    lines += [
        f"| {c.requirement} | {c.measure} | {c.bar} | {c.measured} | {marks[c.passed]} |"
        for c in criteria
    ]
    return lines


def quote(text: str) -> str:
    """As a Markdown quote, so that text from a model or a PDF cannot change the page."""
    return "\n".join(f"> {line}" for line in text.strip().splitlines() or [""])


def sheet(runs: Sequence[Run]) -> list[str]:
    """Every question with each model's answer, and the passages that the answer cites."""
    lines: list[str] = []
    for results in zip(*(run.results for run in runs), strict=True):
        first: QuestionResult = results[0]
        expected = ", ".join(f"{p.file} p.{p.page}" for p in first.expected_pages) or "none"
        lines += ["", f"### {first.id} ({first.type})", "", f"**Question:** {first.question}", ""]
        lines += [f"**Expected:** {first.expected_answer or 'a refusal'} ({expected})"]
        for number, result in enumerate(results, start=1):
            cited = ", ".join(f"{p.file} p.{p.page}" for p in result.cited_pages) or "nothing"
            score = "-" if result.score is None else str(result.score)
            lines += ["", f"**{number}. {runs[number - 1].config.answer_model}**"]
            lines += [f"score {score}, cited {cited}, {result.latency_ms / 1000:.1f} s", ""]
            lines += [quote(result.answer)]
            if result.reason:
                lines += ["", f"Judge: {result.reason}"]
            for place, text in zip(result.cited_pages, result.cited_texts, strict=False):
                lines += ["", f"Cited passage, {place.file} p.{place.page}:", "", quote(text)]
    return lines


def report(
    base: Run, tuned: Run, reference: Run | None, unsupported: int | None
) -> tuple[list[str], bool]:
    """The whole output file, and whether the local model may be switched on."""
    if problems := differences(base, tuned):
        raise StopError("The two local runs cannot be compared: " + "; ".join(problems) + ".")
    runs = [base, tuned]
    lines = ["# Local model against the 20 eval questions", ""]
    if reference is not None:
        problems = differences(reference, tuned)
        if problems:
            lines += [
                f"The run {reference.name} of {reference.started_at:%Y-%m-%d} is NOT comparable "
                "and is left out: " + "; ".join(problems) + ".",
                "",
            ]
        else:
            runs = [reference, *runs]
            lines += [
                f"Column 1 is the run {reference.name} of {reference.started_at:%Y-%m-%d}. It was "
                "not repeated. It was checked against the fine-tuned run: the same questions, "
                "PDFs, index, prompts, judge and top-k, and for each of the "
                f"{len(tuned.results)} questions the search found the same pages in the same "
                "order. So all models were given the same passages. The judge scored it on "
                "another day, and a judge does not always give the same score twice.",
                "",
            ]
    criteria = gate(count(tuned), count(base), unsupported)
    passed = passes(criteria)
    lines += table(runs)
    lines += ["", "## Gate for the local model", ""]
    lines += gate_lines(criteria)
    lines += [
        "",
        "**Decision: the local model may be switched on.**"
        if passed
        else "**Decision: the local model stays switched off (LOCAL_MODEL_ENABLED=false).**",
        "",
        "## All answers side by side",
    ]
    lines += sheet(runs)
    return lines, passed


def parse_arguments(arguments: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Compare answer models and decide the gate.")
    parser.add_argument("--base", type=Path, required=True, help="result of the untrained model")
    parser.add_argument("--tuned", type=Path, required=True, help="result of the fine-tuned one")
    parser.add_argument("--reference", type=Path, help="an earlier run with the default model")
    parser.add_argument("--unsupported", type=int, help="citations that a person found wrong")
    parser.add_argument("--out", type=Path, help="write the report to this Markdown file")
    parsed = parser.parse_args(arguments)
    if parsed.unsupported is not None and parsed.unsupported < 0:
        parser.error("--unsupported cannot be negative")
    return parsed


def main() -> None:
    arguments = parse_arguments()
    try:
        lines, passed = report(
            load(arguments.base),
            load(arguments.tuned),
            load(arguments.reference) if arguments.reference else None,
            arguments.unsupported,
        )
    except StopError as error:
        sys.exit(f"Stopped: {error}")
    end = lines.index("## All answers side by side")
    for line in lines[:end]:
        say(line)
    if arguments.out:
        arguments.out.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
        say(f"Saved with all answers as {arguments.out}")
    sys.exit(0 if passed else 1)


if __name__ == "__main__":
    main()
