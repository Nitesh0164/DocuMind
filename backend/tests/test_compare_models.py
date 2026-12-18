"""Tests for the comparison of answer models and the gate for the local model."""

from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import compare_models
import pytest
from compare_models import Counts, count, differences, gate, passes, report
from run_evals import Place, Question, QuestionResult, Run, StopError, calculate_metrics

from tests.test_run_evals import config, result

ANSWERABLE = [
    Question(
        id=f"q{number:02}",
        type="single",
        question=f"Question {number}?",
        answer=f"Answer {number}",
        sources=[Place(file="a.pdf", page=number)],
    )
    for number in range(1, 16)
]
UNANSWERABLE = [
    Question(id=f"q{number:02}", type="unanswerable", question="Who?", answer=None, sources=[])
    for number in range(16, 21)
]


def make_run(
    name: str = "tuned",
    model: str = "documind-qwen",
    *,
    bad_scores: int = 0,
    missed_citations: int = 0,
    false_refusals: int = 0,
    wrongly_answered: int = 0,
    **changes: object,
) -> Run:
    """A perfect run of 15 answerable and 5 unanswerable questions, made worse on request."""
    results: list[QuestionResult] = []
    for number, question in enumerate(ANSWERABLE):
        refused = number < false_refusals
        results.append(
            result(
                question,
                score=1 if refused else 2 if number < false_refusals + bad_scores else 5,
                refused=refused,
                refusal_correct=not refused,
                citation_hit=number >= missed_citations,
                cited_texts=[f"Passage for {question.id}"],
            )
        )
    for number, question in enumerate(UNANSWERABLE):
        answered = number < wrongly_answered
        results.append(result(question, refused=not answered, refusal_correct=not answered))
    values: dict[str, object] = {
        "name": name,
        "started_at": datetime(2026, 12, 18, tzinfo=UTC),
        "trial": False,
        "complete": True,
        "failure": None,
        "config": config(answer_model=model),
        "index_cost_usd": Decimal(0),
        "metrics": calculate_metrics(results),
        "comparison": None,
        "results": results,
    }
    return Run.model_validate(values | changes)


def counts(
    bad_scores: int = 0,
    missed_citations: int = 0,
    false_refusals: int = 0,
    wrongly_answered: int = 0,
) -> Counts:
    return count(
        make_run(
            bad_scores=bad_scores,
            missed_citations=missed_citations,
            false_refusals=false_refusals,
            wrongly_answered=wrongly_answered,
        )
    )


# Like the untrained model in Phase 7.2: no citations, and it answers nearly everything.
BASE = count(make_run("base", "qwen", bad_scores=5, missed_citations=15, wrongly_answered=4))


def test_counts_are_read_from_a_run() -> None:
    found = counts(bad_scores=2, missed_citations=3, false_refusals=1, wrongly_answered=2)

    assert (found.good_answers, found.answerable) == (12, 15)
    assert (found.citation_hits, found.false_refusals) == (12, 1)
    assert (found.right_refusals, found.unanswerable) == (3, 5)
    assert found.refusal_correct == 17


def test_a_model_at_every_bar_passes() -> None:
    at_the_bar = counts(bad_scores=2, missed_citations=3, false_refusals=1, wrongly_answered=1)

    criteria = gate(at_the_bar, BASE, unsupported=1)

    assert [criterion.passed for criterion in criteria] == [True] * 8
    assert passes(criteria)


@pytest.mark.parametrize(
    ("changes", "unsupported", "failed"),
    [
        ({"bad_scores": 4}, 0, "answers with a score of 4 or 5"),
        ({"missed_citations": 4}, 0, "answers that cite every expected page"),
        ({}, 2, "citations that do not support their sentence (read by a person)"),
        ({"wrongly_answered": 2}, 0, "right refusals of questions without an answer"),
        ({"false_refusals": 2}, 0, "false refusals of questions with an answer"),
    ],
)
def test_one_failed_line_keeps_the_model_off(
    changes: dict[str, int], unsupported: int, failed: str
) -> None:
    criteria = gate(counts(**changes), BASE, unsupported)

    assert failed in [criterion.measure for criterion in criteria if criterion.passed is False]
    assert not passes(criteria)


def test_good_numbers_are_not_enough_below_the_untrained_model() -> None:
    strong_base = count(make_run("base", "qwen", bad_scores=1, missed_citations=2))
    tuned = counts(bad_scores=2, missed_citations=2, wrongly_answered=1)

    failed = [c.measure for c in gate(tuned, strong_base, 0) if c.passed is False]

    assert failed == [
        "good answers, against the untrained model",
        "citation hits, against the untrained model",
        "right decisions to answer or to refuse, against the untrained model",
    ]


def test_without_the_reading_of_a_person_the_gate_is_not_passed() -> None:
    criteria = gate(counts(), BASE, unsupported=None)

    assert [criterion.passed for criterion in criteria].count(None) == 1
    assert not passes(criteria)


def test_the_bars_are_the_ones_that_were_approved_before_the_run() -> None:
    assert (
        compare_models.GOOD_ANSWERS,
        compare_models.CITATION_HITS,
        compare_models.UNSUPPORTED_CITATIONS,
        compare_models.RIGHT_REFUSALS,
        compare_models.FALSE_REFUSALS,
    ) == (12, 12, 1, 4, 1)


# --- Which runs may be compared ---


def test_runs_that_differ_only_in_the_answer_model_are_comparable() -> None:
    luna = make_run("baseline", "gpt-6-luna", config=config(git_commit="old"))

    assert differences(luna, make_run()) == []


def other_pages() -> Run:
    run = make_run()
    first = run.results[0].model_copy(update={"retrieved_pages": [Place(file="b.pdf", page=9)]})
    return run.model_copy(update={"results": [first, *run.results[1:]]})


@pytest.mark.parametrize(
    ("other", "problem"),
    [
        (make_run(config=config(answer_model="x", top_k=3)), "top_k differs"),
        (make_run(config=config(answer_prompt="answer@2")), "answer_prompt differs"),
        (make_run(config=config(judge_model="other")), "judge_model differs"),
        (make_run(config=config(questions_sha256="2")), "questions_sha256 differs"),
        (make_run(trial=True), "one is a trial with a fake OpenAI and the other is not"),
        (make_run(complete=False, failure="q03: llm_error", metrics=None), "tuned is incomplete"),
        (make_run(results=make_run().results[:-1]), "the questions differ"),
        (other_pages(), "q01: the search found other passages"),
    ],
)
def test_runs_that_did_other_work_are_not_comparable(other: Run, problem: str) -> None:
    assert problem in differences(make_run("baseline", "gpt-6-luna"), other)


# --- The report ---


def test_report_has_three_columns_the_gate_and_every_answer() -> None:
    base = make_run("local-base", "qwen", bad_scores=5, missed_citations=15)
    luna = make_run("baseline", "gpt-6-luna")

    lines, passed = report(base, make_run(), luna, unsupported=0)
    text = "\n".join(lines)

    assert passed
    assert "| Answer model | gpt-6-luna | qwen | documind-qwen |" in text
    assert "| Good answers (score 4 or 5) | 15/15 | 10/15 | 15/15 |" in text
    assert "| Citation hits | 15/15 | 0/15 | 15/15 |" in text
    assert "| Right refusals | 5/5 | 5/5 | 5/5 |" in text
    assert "the search found the same pages in the same order" in text
    assert "**Decision: the local model may be switched on.**" in text
    assert text.count("### q") == 20
    assert "> Passage for q01" in text  # what a person reads to check the citation


def test_report_says_that_the_model_stays_off() -> None:
    base = make_run("local-base", "qwen", bad_scores=5, missed_citations=15)

    lines, passed = report(base, make_run(bad_scores=4), None, unsupported=0)

    assert not passed
    assert "**Decision: the local model stays switched off (LOCAL_MODEL_ENABLED=false).**" in lines
    assert (
        "| Factual correctness | answers with a score of 4 or 5 | at least 12 of 15 | 11 | FAIL |"
        in lines
    )


def test_a_reference_that_is_not_comparable_is_left_out_and_named() -> None:
    base = make_run("local-base", "qwen", bad_scores=5, missed_citations=15)
    luna = make_run("baseline", "gpt-6-luna", config=config(answer_prompt="answer@0"))

    lines, _ = report(base, make_run(), luna, unsupported=0)
    text = "\n".join(lines)

    assert "is NOT comparable and is left out: answer_prompt differs" in text
    assert "gpt-6-luna |" not in text


def test_local_runs_that_are_not_comparable_stop_the_report() -> None:
    with pytest.raises(StopError, match="the search found other passages"):
        report(make_run("local-base", "qwen"), other_pages(), None, unsupported=0)


def test_text_of_a_model_cannot_change_the_page() -> None:
    assert compare_models.quote("# Title\n| a | b |") == "> # Title\n> | a | b |"


def test_report_is_written_and_the_exit_code_says_the_decision(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    files = {}
    for name, run in [
        ("base", make_run("local-base", "qwen", bad_scores=5, missed_citations=15)),
        ("tuned", make_run()),
    ]:
        files[name] = tmp_path / f"{name}.json"
        files[name].write_text(run.model_dump_json(), encoding="utf-8")
    out = tmp_path / "report.md"
    arguments = ["x", "--base", str(files["base"]), "--tuned", str(files["tuned"])]
    monkeypatch.setattr("sys.argv", [*arguments, "--out", str(out)])

    with pytest.raises(SystemExit) as stopped:
        compare_models.main()

    assert stopped.value.code == 1  # nobody has read the citations yet
    assert "not counted yet" in capsys.readouterr().out
    assert "### q20" in out.read_text(encoding="utf-8")

    monkeypatch.setattr("sys.argv", [*arguments, "--unsupported", "0"])
    with pytest.raises(SystemExit) as stopped:
        compare_models.main()
    assert stopped.value.code == 0
