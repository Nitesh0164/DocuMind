"""Tests for the eval runner. No database, and OpenAI is a fake."""

import argparse
import json
from collections.abc import AsyncGenerator, Sequence
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import httpx2
import pytest
import run_evals
from run_evals import (
    Evaluator,
    Judge,
    Metrics,
    Place,
    Question,
    QuestionResult,
    Run,
    RunConfig,
    StopError,
)
from sqlalchemy import make_url

from app.ingestion.pdf import PdfChunk
from app.llm.base import LLMUnavailableError, TokenUsage
from app.llm.local_provider import LocalProvider
from app.llm.openai_embeddings import EMBEDDING_MODEL
from app.llm.pricing import EMBEDDING_PRICES, calculate_cost
from app.llm.tokenizer import load_tokenizer
from app.models import UserRole
from app.schemas.chat import ChatDone, ChatSource, ChatText, ModelChoice
from app.services.chat import ChatService
from app.services.retrieval import Passage
from app.vectorstore.chroma import collection_name
from tests.llm_fakes import FakeOpenAI, Reply
from tests.llm_fakes import answer as openai_answer
from tests.test_llm_service import FakeGuard, make_service

P1, P2 = Place(file="a.pdf", page=1), Place(file="a.pdf", page=2)
QUESTION = Question(id="q01", type="single", question="How long?", answer="15 hours", sources=[P1])
UNKNOWN = Question(id="q02", type="unanswerable", question="Who?", answer=None, sources=[])
APP_URL = "postgresql+asyncpg://documind:secret@127.0.0.1:5433/documind"


def result(question: Question = QUESTION, **changes: object) -> QuestionResult:
    """A perfect result."""
    known = question.answer is not None
    values: dict[str, Any] = {
        "id": question.id,
        "type": question.type,
        "question": question.question,
        "expected_answer": question.answer,
        "expected_pages": question.sources,
        "answer": "15 hours [1].",
        "refused": not known,
        "refusal_correct": True,
        "retrieved_pages": question.sources,
        "cited_pages": question.sources,
        "retrieval_hit": known or None,
        "citation_hit": known or None,
        "score": 5 if known else None,
        "reason": "ok" if known else None,
        "latency_ms": 100,
        "app_cost_usd": Decimal("0.0002"),
        "judge_cost_usd": Decimal("0.0001"),
        "cost_is_estimate": False,
    }
    return QuestionResult(**(values | changes))


def config(**changes: object) -> RunConfig:
    values: dict[str, Any] = {
        "answer_model": "gpt-6-luna",
        "judge_model": "gpt-6-luna",
        "embedding_model": "text-embedding-3-small",
        "answer_prompt": "answer@1",
        "judge_prompt": "judge@1",
        "top_k": 5,
        "chunk_tokens": 512,
        "overlap_tokens": 64,
        "questions_sha256": "1",
        "documents": [{"file": "a.pdf", "sha256": "2", "chunks": 3, "index_id": UUID(int=1)}],
        "git_commit": "abc",
        "git_dirty": False,
    }
    return RunConfig(**(values | changes))


def save_run(folder: Path, **changes: object) -> Path:
    values: dict[str, Any] = {
        "name": "baseline",
        "started_at": datetime.now(UTC),
        "trial": True,
        "complete": True,
        "failure": None,
        "config": config(),
        "index_cost_usd": Decimal(0),
        "metrics": None,
        "comparison": None,
        "results": [result(), result(UNKNOWN)],
    }
    path = folder / "baseline.json"
    path.write_text(Run(**(values | changes)).model_dump_json(), encoding="utf-8")
    return path


def reply(text: str) -> httpx2.Response:
    """What OpenAI sends if the judge writes this text."""
    message = {"role": "assistant", "content": text}
    return openai_answer(choices=[{"index": 0, "message": message, "finish_reason": "stop"}])


# --- Scoring ---


@pytest.mark.parametrize(
    ("expected", "found", "hit"),
    [
        ([P1], [P2, P1], True),
        ([P1], [P2], False),
        ([P1], [], False),
        ([P1, P2], [P1], False),  # a question about two pages needs both
        ([P1, P2], [P2, P1], True),
        ([], [P1], None),
    ],
)
def test_hit(expected: list[Place], found: list[Place], hit: bool | None) -> None:
    assert run_evals.is_hit(expected, found) is hit


def test_percentiles() -> None:
    values = list(range(20, 0, -1))

    assert run_evals.percentile(values, 50) == 10
    assert run_evals.percentile(values, 95) == 19
    assert run_evals.percentile([7], 95) == 7


def test_metrics() -> None:
    metrics = run_evals.calculate_metrics(
        [
            result(latency_ms=300),
            result(id="q03", score=3, citation_hit=False),
            result(id="q04", score=1, refused=True, refusal_correct=False, citation_hit=False),
            result(UNKNOWN),
            result(UNKNOWN, id="q05", refused=False, refusal_correct=False),
        ]
    )

    assert metrics == Metrics(
        correctness_average=3.0,
        good_answers=1,
        citation_hits=1,
        retrieval_hits=3,
        answerable=3,
        refusal_correct=3,
        wrongly_answered=["q05"],
        wrongly_refused=["q04"],
        questions=5,
        latency_p50_ms=100,
        latency_p95_ms=300,
        app_cost_usd=Decimal("0.0010"),
        judge_cost_usd=Decimal("0.0005"),
    )


def test_comparison_lists_every_change() -> None:
    old = [result(score=4), result(UNKNOWN)]
    new = [
        result(score=5, citation_hit=False),
        result(UNKNOWN, refused=False, refusal_correct=False),
    ]

    comparison = run_evals.compare("b.json", old, new)

    assert comparison.worse == ["q01 citation: 1 -> 0", "q02 refusal: 1 -> 0"]
    assert comparison.better == ["q01 score: 4 -> 5"]


# --- The judge ---


@pytest.mark.parametrize(
    ("text", "score"),
    [
        ('{"reason": "Same.", "score": 5}', 5),
        ('```json\n{"reason": "Same.", "score": 1}\n```', 1),
        ('{"reason": "Same.", "score": 6}', None),
        ('{"reason": "Same.", "score": "5"}', None),
        ('{"reason": "Same.", "score": 4.5}', None),
        ('{"score": 5}', None),
        ("Score: 5", None),
    ],
)
def test_verdict(text: str, score: int | None) -> None:
    verdict = run_evals.parse_verdict(text)

    assert (verdict.score if verdict else None) == score


async def test_judge_is_paid_by_the_cost_guard() -> None:
    guard = FakeGuard()
    openai = FakeOpenAI(reply("no JSON"), reply('{"reason": "Same.", "score": 5}'))

    verdict = await Judge(make_service(openai, guard), uuid4()).grade(QUESTION, "15 hours [1][3].")

    assert verdict.score == 5
    assert guard.steps == ["reserve", "settle"] * 2
    rules, content = openai.requests[0]["messages"]
    assert '"score": 5' in rules["content"]
    assert json.loads(content["content"]) == {
        "question": "How long?",
        "expected_answer": "15 hours",
        "answer": "15 hours.",
    }


async def test_judge_without_a_verdict_stops_the_run() -> None:
    openai = FakeOpenAI(reply("?"), reply("?"))

    with pytest.raises(StopError):
        await Judge(make_service(openai, FakeGuard()), uuid4()).grade(QUESTION, "15 hours")


@pytest.mark.parametrize(
    ("question", "score"), [(QUESTION, 1), (UNKNOWN, None)], ids=["wrong refusal", "right refusal"]
)
async def test_refusal_needs_no_judge(question: Question, score: int | None) -> None:
    evaluator = object.__new__(Evaluator)  # without a judge, so asking one would fail

    verdict = await evaluator._grade(question, "", refused=True)

    assert (verdict.score if verdict else None) == score


class FakeChat(ChatService):
    """Answers with a refusal that cost something."""

    def __init__(self, cost: Decimal | None, sources: list[ChatSource] | None = None) -> None:
        self.cost = cost
        self.sources = sources or []
        self.asked: list[ModelChoice] = []

    async def answer(
        self,
        user_id: UUID,
        question: str,
        session_id: UUID | None,
        model: ModelChoice = "default",
        role: UserRole | None = None,
        *,
        visitor_id: UUID | None = None,
    ) -> AsyncGenerator[ChatText | ChatDone]:
        self.asked.append(model)
        yield ChatText(text="I do not know.")
        yield ChatDone(
            session_id=uuid4(),
            message_id=uuid4(),
            refused=not self.sources,
            sources=self.sources,
            cost_usd=self.cost,
        )


async def evaluate(
    cost: Decimal | None,
    monkeypatch: pytest.MonkeyPatch,
    chat: FakeChat | None = None,
    found: Sequence[Passage] = (),
    model: ModelChoice = "default",
) -> QuestionResult:
    async def costs_of_the_judge(*_: object) -> run_evals.Costs:
        return run_evals.Costs(total=Decimal("0.00002"), is_estimate=True)

    monkeypatch.setattr(run_evals, "read_costs", costs_of_the_judge)
    evaluator = object.__new__(Evaluator)
    evaluator.__dict__.update(
        _chat=chat or FakeChat(cost),
        _retrieval=SimpleNamespace(found=found),
        _run_id="1",
        _sessions=None,
        _user_id=uuid4(),
        _model=model,
    )
    return await evaluator.evaluate(UNKNOWN)


async def test_chat_tells_its_own_cost(monkeypatch: pytest.MonkeyPatch) -> None:
    result = await evaluate(Decimal("0.0003"), monkeypatch)

    assert (result.app_cost_usd, result.judge_cost_usd) == (Decimal("0.0003"), Decimal("0.00002"))
    assert result.cost_is_estimate


async def test_unknown_cost_stops_the_run(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(StopError, match="cost"):
        await evaluate(None, monkeypatch)


@pytest.mark.parametrize("model", ["default", "local"])
async def test_the_chosen_model_is_asked_through_the_chat_of_the_app(
    monkeypatch: pytest.MonkeyPatch, model: ModelChoice
) -> None:
    chat = FakeChat(Decimal(0))

    await evaluate(Decimal(0), monkeypatch, chat, model=model)

    assert chat.asked == [model]


async def test_the_text_of_each_cited_passage_is_kept_for_reading(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    found = [
        Passage(uuid4(), uuid4(), "a.pdf", page, text) for page, text in [(1, "One"), (2, "Two")]
    ]
    cited = [
        ChatSource(
            number=2,
            document_id=found[1].document_id,
            chunk_id=found[1].chunk_id,
            filename="a.pdf",
            page=2,
        )
    ]

    result = await evaluate(Decimal(0), monkeypatch, FakeChat(Decimal(0), cited), found)

    assert (result.cited_pages, result.cited_texts) == ([P2], ["Two"])  # not the uncited one


def test_old_results_without_the_cited_texts_can_still_be_read() -> None:
    old = result().model_dump(mode="json")
    del old["cited_texts"]

    assert QuestionResult.model_validate(old).cited_texts == []


# --- The local model ---


def models_reply(*names: str) -> httpx2.Response:
    data = [{"id": name, "object": "model", "created": 1, "owned_by": "llamacpp"} for name in names]
    return httpx2.Response(200, json={"object": "list", "data": data})


async def test_local_run_needs_the_model_that_its_result_will_name() -> None:
    await run_evals.check_local_model(FakeOpenAI(models_reply("tuned")).client, "tuned")

    problems: list[tuple[Reply, str]] = [
        (models_reply("base"), "llama-server runs base"),
        (models_reply(), "no model"),
        (httpx2.ConnectError("refused"), "does not answer"),
    ]
    for served, message in problems:
        with pytest.raises(StopError, match=message):
            await run_evals.check_local_model(FakeOpenAI(served).client, "tuned")


def pdf() -> run_evals.Pdf:
    chunk = PdfChunk(page=1, text="Cats sleep 15 hours. " * 20, tokens=[1] * 100)
    return run_evals.Pdf(Path("a.pdf"), "1", [chunk, chunk])


def test_local_answers_cost_only_the_search_but_the_judge_is_still_paid() -> None:
    luna = FakeOpenAI().provider()
    local = LocalProvider(FakeOpenAI().client, "tuned", timeout=5, max_concurrent=1)
    questions = [QUESTION, UNKNOWN]

    paid = run_evals.estimate_cost(luna, luna, [pdf()], questions, 5, index_exists=True)
    free = run_evals.estimate_cost(local, luna, [pdf()], questions, 5, index_exists=True)

    assert free.judge == paid.judge > 0
    assert 0 < free.answers < paid.answers  # the embedding of each question is left
    assert free.answers == sum(
        calculate_cost(
            EMBEDDING_PRICES[EMBEDDING_MODEL],
            TokenUsage(len(load_tokenizer()(question.question)), 0),
        )
        for question in questions
    )
    # The budget must hold the largest single call. Without paid answers, that is the judge.
    assert 0 < free.largest_reservation < paid.largest_reservation


# --- Which runs count ---


class FakeEvaluator(Evaluator):
    def __init__(self, *outcomes: QuestionResult | Exception) -> None:
        self.outcomes = list(outcomes)

    async def evaluate(self, question: Question) -> QuestionResult:
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


async def test_run_stops_at_the_first_failure() -> None:
    evaluator = FakeEvaluator(result(), LLMUnavailableError("x", uncertain_attempts=0), result())

    results, failure = await run_evals.ask_all(evaluator, [QUESTION, UNKNOWN, QUESTION])

    assert [r.id for r in results] == ["q01"]
    assert failure == "q02: llm_unavailable"
    assert len(evaluator.outcomes) == 1  # not asked any more


def test_complete_run_is_a_baseline_for_another_top_k(tmp_path: Path) -> None:
    path = save_run(tmp_path)

    run = run_evals.load_baseline(
        path, config(top_k=3, git_commit="def"), [QUESTION, UNKNOWN], trial=True
    )

    assert run.config.top_k == 5


OTHER_INDEX = [{"file": "a.pdf", "sha256": "2", "chunks": 3, "index_id": UUID(int=9)}]


@pytest.mark.parametrize(
    ("saved", "message"),
    [
        ({"complete": False, "failure": "q02: llm_error"}, "incomplete"),
        ({"results": [result()]}, "incomplete"),  # even if it claims to be complete
        ({"trial": False}, "cannot be compared"),
        ({"config": config(documents=OTHER_INDEX)}, "documents"),
        ({"config": config(answer_prompt="answer@2")}, "answer_prompt"),
        ({"config": config(answer_model="other")}, "answer_model"),
        ({"config": config(questions_sha256="9")}, "questions_sha256"),
    ],
)
def test_invalid_baseline(tmp_path: Path, saved: dict[str, object], message: str) -> None:
    path = save_run(tmp_path, **saved)

    with pytest.raises(StopError, match=message):
        run_evals.load_baseline(path, config(top_k=3), [QUESTION, UNKNOWN], trial=True)


def test_code_must_be_the_same_as_in_the_baseline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = save_run(tmp_path, trial=False)
    monkeypatch.setattr(run_evals, "git", lambda *_: "backend/src/app/main.py")

    with pytest.raises(StopError, match="code has changed"):
        run_evals.load_baseline(path, config(top_k=3), [QUESTION, UNKNOWN], trial=False)


def test_result_is_never_overwritten(tmp_path: Path) -> None:
    day = datetime(2026, 12, 16, tzinfo=UTC)
    path = run_evals.result_path(tmp_path, "baseline", day)
    assert path.name == "2026-12-16-baseline.json"
    path.touch()

    with pytest.raises(StopError):
        run_evals.result_path(tmp_path, "baseline", day)


# --- Isolation and arguments ---


@pytest.mark.parametrize("trial", [True, False])
def test_evals_never_use_the_data_of_the_app(trial: bool) -> None:
    url = run_evals.evals_url(APP_URL, trial=trial)

    assert url.database == ("documind_eval_trial" if trial else "documind_eval")
    assert run_evals.evals_collection(trial=trial) != collection_name("text-embedding-3-small")


def test_trial_and_real_run_are_separate() -> None:
    assert run_evals.evals_collection(trial=True) != run_evals.evals_collection(trial=False)


async def test_other_databases_are_refused() -> None:
    with pytest.raises(StopError, match="not a database of the evals"):
        await run_evals.prepare_database(make_url(APP_URL))

    with pytest.raises(StopError, match="this computer"):
        run_evals.evals_url("postgresql+asyncpg://a:b@db.example.com/documind", trial=False)


@pytest.mark.parametrize(
    "arguments",
    [
        ["--name", "../x"],
        ["--name", "x", "--top-k", "3"],  # an experiment without a baseline
        ["--name", "x", "--top-k", "11", "--compare-to", "b.json"],
    ],
)
def test_wrong_arguments(arguments: list[str]) -> None:
    with pytest.raises(SystemExit):
        run_evals.parse_arguments(arguments)


def test_nothing_is_paid_by_default() -> None:
    parsed: argparse.Namespace = run_evals.parse_arguments(["--name", "baseline"])

    assert (parsed.yes, parsed.top_k, parsed.compare_to) == (False, 5, None)
    assert parsed.answer_model == "default"  # OpenAI, unless the local model is asked for


def test_the_local_model_is_chosen_by_name_only() -> None:
    parsed = run_evals.parse_arguments(["--name", "x", "--answer-model", "local"])

    assert parsed.answer_model == "local"
    with pytest.raises(SystemExit):
        run_evals.parse_arguments(["--name", "x", "--answer-model", "gpt-9"])
