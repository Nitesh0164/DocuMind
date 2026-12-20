"""Tests for streamed answers and what they cost. OpenAI and the cost guard are fakes."""

import asyncio
from contextlib import aclosing
from uuid import uuid4

import httpx2
import pytest

from app.llm.base import ChatMessage, LLMError, LLMUnavailableError, TokenUsage
from app.llm.openai_provider import OpenAIProvider
from app.llm.pricing import PRICES, charge_for, highest_usage
from app.llm.prompts import Prompt
from app.llm.tracing import LLMTracer
from app.services.cost_guard import DailyLimitError
from app.services.llm import LLMService, StreamOutcome
from tests.conftest import ReadLogs
from tests.llm_fakes import PROMPT, FakeOpenAI, Reply, StreamedAnswer, error
from tests.test_llm_service import NO_TRACING, FakeGuard, FakeLangfuse, make_service

MESSAGES = [ChatMessage("user", PROMPT)]
TEST_PROMPT = Prompt("test", "1", "x")
HIGHEST = charge_for(PRICES["gpt-6-luna"], highest_usage(MESSAGES, 1000))  # per attempt
PRICE = PRICES["gpt-6-luna"]
REAL = charge_for(PRICE, TokenUsage(2000, 100, cached_tokens=1000, cache_write_tokens=400))
LOST = httpx2.ReadError("connection lost")


@pytest.fixture
def guard() -> FakeGuard:
    return FakeGuard()


async def read(service: LLMService, pieces: list[str] | None = None) -> list[str]:
    """Read the whole stream. `pieces` also keeps what came before an error."""
    pieces = [] if pieces is None else pieces
    stream = service.stream(MESSAGES, operation="chat", user_id=uuid4(), prompt=TEST_PROMPT)
    async with aclosing(stream):
        async for piece in stream:
            pieces.append(piece)
    return pieces


async def test_pieces_arrive_and_the_real_cost_is_charged(
    guard: FakeGuard, read_logs: ReadLogs
) -> None:
    streamed = StreamedAnswer("Hello", " there")
    openai = FakeOpenAI(streamed.response())

    assert await read(make_service(openai, guard)) == ["Hello", " there"]

    assert openai.requests[0]["stream_options"] == {"include_usage": True}
    assert openai.requests[0]["reasoning_effort"] == "none"
    assert guard.reserved == HIGHEST.times(3)
    assert guard.settled == (REAL, False)
    assert streamed.closed
    assert "Hello" not in str(read_logs())


@pytest.mark.parametrize(
    ("problems", "uncertain"),
    [([error(500)], 1), ([error(429)], 0), ([LOST, error(503)], 2)],
)
async def test_retries_before_the_first_text(
    guard: FakeGuard, problems: list[Reply], uncertain: int
) -> None:
    openai = FakeOpenAI(*problems, StreamedAnswer("Hello").response())

    assert await read(make_service(openai, guard)) == ["Hello"]

    assert guard.settled == (REAL.plus(HIGHEST.times(uncertain)), uncertain > 0)


async def test_stream_that_breaks_before_the_first_text_is_repeated(guard: FakeGuard) -> None:
    broken = StreamedAnswer(problem=LOST)
    openai = FakeOpenAI(broken.response(), StreamedAnswer("Hello").response())

    assert await read(make_service(openai, guard)) == ["Hello"]

    assert broken.closed
    assert guard.settled == (REAL.plus(HIGHEST), True)


@pytest.mark.parametrize(
    "broken",
    [StreamedAnswer("Half", problem=LOST), StreamedAnswer("Half", finish_reason=None)],
    ids=["connection lost", "end missing"],
)
async def test_nothing_is_repeated_after_the_first_text(
    guard: FakeGuard, broken: StreamedAnswer
) -> None:
    openai = FakeOpenAI(error(500), broken.response())
    pieces: list[str] = []

    with pytest.raises(LLMUnavailableError):
        await read(make_service(openai, guard), pieces)

    assert pieces == ["Half"]
    assert len(openai.requests) == 2
    assert guard.settled == (HIGHEST.times(2), True)


async def test_highest_cost_if_the_usage_is_missing(guard: FakeGuard) -> None:
    openai = FakeOpenAI(error(500), StreamedAnswer("Hello", usage=False).response())

    assert await read(make_service(openai, guard)) == ["Hello"]

    assert guard.settled == (HIGHEST.times(2), True)


async def test_failed_call_costs_nothing_if_it_was_refused(guard: FakeGuard) -> None:
    with pytest.raises(LLMError):
        await read(make_service(FakeOpenAI(error(401)), guard))

    assert guard.steps == ["reserve", "release"]


async def test_limit_stops_the_call(guard: FakeGuard) -> None:
    guard.limit_reached = True
    openai = FakeOpenAI()

    with pytest.raises(DailyLimitError):
        await read(make_service(openai, guard))

    assert openai.requests == []


async def test_cancelled_while_text_arrives(guard: FakeGuard) -> None:
    """The stream is closed, and each attempt that was made is charged with its maximum."""
    streamed = StreamedAnswer("One", "Two", pause_after=1)
    openai = FakeOpenAI(error(500), streamed.response())
    pieces: list[str] = []
    task = asyncio.create_task(read(make_service(openai, guard), pieces))
    await streamed.paused.wait()

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert pieces == ["One"]
    assert streamed.closed
    assert guard.settled == (HIGHEST.times(2), True)


async def test_reader_stops_without_a_cancellation(guard: FakeGuard) -> None:
    streamed = StreamedAnswer("One", "Two")
    service = make_service(FakeOpenAI(streamed.response()), guard)
    stream = service.stream(MESSAGES, operation="chat", user_id=uuid4(), prompt=TEST_PROMPT)
    async with aclosing(stream):
        assert await anext(stream) == "One"

    assert streamed.closed
    assert guard.settled == (HIGHEST, True)


async def test_cancelled_before_the_first_text_keeps_the_reservation(guard: FakeGuard) -> None:
    openai = FakeOpenAI()
    openai.may_answer.clear()
    task = asyncio.create_task(read(make_service(openai, guard)))
    await openai.arrived.acquire()

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert guard.steps == ["reserve"]


async def test_slow_stream_is_stopped(guard: FakeGuard) -> None:
    streamed = StreamedAnswer("One", "Two", pause_after=1)
    provider = OpenAIProvider(
        FakeOpenAI(streamed.response()).client, "gpt-6-luna", stream_timeout=0.05
    )

    with pytest.raises(LLMUnavailableError):
        await read(LLMService(provider, NO_TRACING, guard))

    assert streamed.closed
    assert guard.settled == (HIGHEST, True)


async def test_trace_has_the_cost_but_no_text(guard: FakeGuard) -> None:
    langfuse = FakeLangfuse()
    openai = FakeOpenAI(StreamedAnswer("Hello").response())

    await read(make_service(openai, guard, LLMTracer(langfuse.client, capture_content=False)))

    span = str(langfuse.read_one())
    assert "test@1" in span
    assert str(float(REAL.cost)) in span
    assert "Hello" not in span
    assert PROMPT not in span


@pytest.mark.parametrize(
    ("finish_reason", "is_complete"),
    [("stop", True), ("length", False), ("content_filter", False)],
)
async def test_caller_can_learn_how_the_stream_ended(
    guard: FakeGuard, finish_reason: str, is_complete: bool
) -> None:
    openai = FakeOpenAI(StreamedAnswer("Hello", finish_reason=finish_reason).response())
    outcome = StreamOutcome()
    assert (outcome.finish_reason, outcome.is_complete) == (None, False)  # nothing has ended

    stream = make_service(openai, guard).stream(
        MESSAGES, operation="chat", user_id=uuid4(), prompt=TEST_PROMPT, outcome=outcome
    )
    async with aclosing(stream):
        pieces = [piece async for piece in stream]

    assert pieces == ["Hello"]
    assert (outcome.finish_reason, outcome.is_complete) == (finish_reason, is_complete)


async def test_stream_that_the_caller_leaves_early_has_no_outcome(guard: FakeGuard) -> None:
    openai = FakeOpenAI(StreamedAnswer("Hello", " there").response())
    outcome = StreamOutcome()

    stream = make_service(openai, guard).stream(
        MESSAGES, operation="chat", user_id=uuid4(), prompt=TEST_PROMPT, outcome=outcome
    )
    async with aclosing(stream):
        assert await anext(stream) == "Hello"

    assert not outcome.is_complete
