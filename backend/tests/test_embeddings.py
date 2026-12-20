"""Tests for buying embeddings. OpenAI, Langfuse and the cost guard are fakes."""

import asyncio
from decimal import Decimal
from typing import Any
from uuid import uuid4

import httpx2
import pytest
from structlog.contextvars import bound_contextvars

from app.llm.base import LLMError, LLMUnavailableError
from app.llm.pricing import Charge
from app.llm.tracing import LLMTracer
from app.services.cost_guard import DailyLimitError
from app.services.embeddings import EmbeddingService
from tests.conftest import ReadLogs
from tests.llm_fakes import FakeEmbeddings, embedding_answer, error, fake_vector
from tests.test_llm_service import NO_TRACING, FakeGuard, FakeLangfuse

USER_ID = uuid4()
TEXTS = [[1, 2, 3], [4] * 500, [5]]
ONE_ATTEMPT = Charge(504, 0, Decimal("0.00001008"))  # 504 tokens at $0.02 per million


def make_service(
    openai: FakeEmbeddings, guard: FakeGuard, tracer: LLMTracer = NO_TRACING
) -> EmbeddingService:
    return EmbeddingService(openai.embeddings(), tracer, guard)


@pytest.fixture
def guard() -> FakeGuard:
    return FakeGuard()


async def test_vectors_are_bought_and_all_attempts_reserved(guard: FakeGuard) -> None:
    openai = FakeEmbeddings()

    vectors = await make_service(openai, guard).embed(TEXTS, user_id=USER_ID)

    assert vectors == [fake_vector(text) for text in TEXTS]
    assert openai.requests[0]["model"] == "text-embedding-3-small"
    assert openai.requests[0]["input"] == TEXTS  # token numbers, so the count is exact
    assert guard.steps == ["reserve", "settle"]
    assert guard.reserved == ONE_ATTEMPT.times(3)
    assert guard.settled == (ONE_ATTEMPT, False)


LOST = httpx2.ReadError("connection lost")


@pytest.mark.parametrize(
    ("problems", "attempts_paid", "works"),
    [
        ([error(500)], 2, True),
        ([LOST, error(500)], 3, True),
        ([error(429)], 1, True),  # refused, so not billed
        ([error(429), LOST], 2, True),
        ([LOST, LOST, LOST], 3, False),
        ([error(500), error(429), LOST], 2, False),
        ([error(500), error(401)], 1, False),
    ],
)
async def test_every_attempt_that_may_be_billed_is_counted(
    guard: FakeGuard, problems: list[Any], attempts_paid: int, works: bool
) -> None:
    service = make_service(FakeEmbeddings(*problems), guard)

    if works:
        await service.embed(TEXTS, user_id=USER_ID)
    else:
        with pytest.raises(LLMError):
            await service.embed(TEXTS, user_id=USER_ID)

    assert guard.reserved == ONE_ATTEMPT.times(3)
    assert guard.settled == (ONE_ATTEMPT.times(attempts_paid), attempts_paid > 1 or not works)


@pytest.mark.parametrize("problems", [[error(401)], [error(429)] * 3, [error(400)]])
async def test_refused_call_costs_nothing(guard: FakeGuard, problems: list[Any]) -> None:
    with pytest.raises(LLMError):
        await make_service(FakeEmbeddings(*problems), guard).embed(TEXTS, user_id=USER_ID)

    assert guard.steps == ["reserve", "release"]


async def test_cancelled_call_stays_reserved(guard: FakeGuard) -> None:
    openai = FakeEmbeddings()
    openai.may_answer.clear()
    task = asyncio.create_task(make_service(openai, guard).embed(TEXTS, user_id=USER_ID))
    await openai.arrived.acquire()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert guard.steps == ["reserve"]


async def test_openai_is_not_asked_above_the_limit(guard: FakeGuard) -> None:
    guard.limit_reached = True
    openai = FakeEmbeddings()

    with pytest.raises(DailyLimitError):
        await make_service(openai, guard).embed(TEXTS, user_id=USER_ID)

    assert openai.requests == []


def changed_answer(change: str) -> httpx2.Response:
    body = embedding_answer(TEXTS)
    match change:
        case "one missing":
            body["data"].pop()
        case "same twice":
            body["data"][1]["index"] = 0
        case "wrong length":
            body["data"][1]["embedding"] = [0.5]
    return httpx2.Response(200, json=body)


@pytest.mark.parametrize("change", ["one missing", "same twice", "wrong length"])
async def test_incomplete_answer_is_refused_but_counted(guard: FakeGuard, change: str) -> None:
    with pytest.raises(LLMError) as raised:
        await make_service(FakeEmbeddings(changed_answer(change)), guard).embed(
            TEXTS, user_id=USER_ID
        )

    assert not isinstance(raised.value, LLMUnavailableError)
    assert guard.settled == (ONE_ATTEMPT, True)


async def test_vectors_are_put_in_the_right_order(guard: FakeGuard) -> None:
    body = embedding_answer(TEXTS)
    body["data"].reverse()

    vectors = await make_service(FakeEmbeddings(httpx2.Response(200, json=body)), guard).embed(
        TEXTS, user_id=USER_ID
    )

    assert vectors == [fake_vector(text) for text in TEXTS]


async def test_higher_bill_than_expected_is_recorded_and_reported(
    guard: FakeGuard, read_logs: ReadLogs
) -> None:
    body = embedding_answer(TEXTS)
    body["usage"] = {"prompt_tokens": 1000, "total_tokens": 1000}

    await make_service(FakeEmbeddings(httpx2.Response(200, json=body)), guard).embed(
        TEXTS, user_id=USER_ID
    )

    assert guard.settled == (Charge(1000, 0, Decimal("0.00002")), False)
    assert "embedding_tokens_underestimated" in [line["event"] for line in read_logs()]


async def test_trace_has_numbers_but_no_content(guard: FakeGuard) -> None:
    langfuse = FakeLangfuse()
    tracer = LLMTracer(langfuse.client, capture_content=True)

    with bound_contextvars(request_id="request-1"):
        await make_service(FakeEmbeddings(), guard, tracer).embed([[777_777]], user_id=USER_ID)

    record = str(langfuse.read_one())
    assert "embedding" in record
    assert "text-embedding-3-small" in record
    assert "request-1" in record
    assert "777777" not in record


async def test_highest_cost_is_what_a_call_for_that_many_tokens_reserves(
    guard: FakeGuard,
) -> None:
    """The agent asks for it before a search, to know if its budget is enough."""
    service = make_service(FakeEmbeddings(), guard)

    await service.embed(TEXTS, user_id=USER_ID)  # 504 tokens

    assert guard.reserved is not None
    assert service.highest_cost(504) == guard.reserved.cost == ONE_ATTEMPT.times(3).cost
    assert service.highest_cost(0) == 0
    assert service.highest_cost(1008) == 2 * service.highest_cost(504)
