"""Tests for LLMService and its tracing. OpenAI, Langfuse and the cost guard are fakes."""

import asyncio
from collections.abc import Callable
from contextlib import suppress
from decimal import Decimal
from itertools import product
from typing import Any
from uuid import UUID, uuid4

import httpx2
import pytest
from langfuse import Langfuse
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from pydantic import SecretStr
from structlog.contextvars import bound_contextvars

from app.core.config import get_settings
from app.llm.base import ChatMessage, ImageInput, LLMError, NamedModel
from app.llm.pricing import PRICES, Charge, charge_for, highest_usage
from app.llm.prompts import Prompt
from app.llm.tracing import LLMTracer, create_langfuse_client
from app.services.cost_guard import CostGuard, DailyLimitError
from app.services.llm import LLMService
from tests.conftest import ReadLogs
from tests.llm_fakes import (
    ANSWER,
    API_KEY,
    PROMPT,
    SEARCH_TOOL,
    FakeOpenAI,
    Reply,
    answer,
    error,
    tool_call_answer,
)

MESSAGES = [ChatMessage("user", PROMPT)]
USER_ID = uuid4()
# The most that one attempt with these messages can cost.
HIGHEST = charge_for(PRICES["gpt-6-luna"], highest_usage(MESSAGES, 1000))
NO_TRACING = LLMTracer(None, capture_content=False)


class FakeGuard(CostGuard):
    """Remembers what it was asked to do. The real one is tested with PostgreSQL."""

    def __init__(self) -> None:
        self.steps: list[str] = []
        self.reserved: Charge | None = None
        self.settled: tuple[Charge, bool] | None = None
        self.limit_reached = False

    async def reserve(
        self, provider: NamedModel, highest: Charge, *, operation: str, user_id: UUID | None
    ) -> UUID:
        if self.limit_reached:
            raise DailyLimitError
        self.steps.append("reserve")
        self.reserved = highest
        return uuid4()

    async def settle(
        self, reservation: UUID, charge: Charge, latency_ms: int, *, is_estimate: bool
    ) -> None:
        self.steps.append("settle")
        self.settled = (charge, is_estimate)

    async def release(self, reservation: UUID) -> None:
        self.steps.append("release")


@pytest.fixture
def guard() -> FakeGuard:
    return FakeGuard()


def make_service(
    openai: FakeOpenAI, guard: FakeGuard, tracer: LLMTracer = NO_TRACING
) -> LLMService:
    return LLMService(openai.provider(), tracer, guard)


class FakeLangfuse:
    """The real Langfuse client, but its records stay in memory."""

    def __init__(self) -> None:
        self.exporter = InMemorySpanExporter()
        # Langfuse keeps one client per public key, so each test needs its own key.
        self.client = Langfuse(
            public_key=f"pk-{uuid4()}",
            secret_key="sk-test",  # noqa: S106
            span_exporter=self.exporter,
        )

    def read_one(self) -> dict[str, Any]:
        self.client.flush()
        (span,) = self.exporter.get_finished_spans()
        return {"name": span.name, **(span.attributes or {})}


async def test_call_is_reserved_then_settled_with_the_real_cost(guard: FakeGuard) -> None:
    result = await make_service(FakeOpenAI(answer()), guard).complete(
        MESSAGES, operation="chat", user_id=USER_ID
    )

    assert result.text == ANSWER
    assert guard.steps == ["reserve", "settle"]
    assert guard.reserved == HIGHEST.times(3)  # one for each attempt
    assert guard.settled == (Charge(2000, 100, Decimal("0.00017")), False)


async def test_call_with_tools_reserves_them_too_and_returns_what_the_model_asks_for(
    guard: FakeGuard,
) -> None:
    openai = FakeOpenAI(tool_call_answer(("search_documents", '{"query": "notice"}')))
    service = make_service(openai, guard)
    estimate = service.estimate(MESSAGES, 1000, [SEARCH_TOOL])

    result = await service.complete(
        MESSAGES, operation="agent", user_id=USER_ID, tools=[SEARCH_TOOL]
    )

    assert [call.name for call in result.tool_calls] == ["search_documents"]
    assert openai.requests[0]["tools"][0]["function"]["name"] == "search_documents"
    highest = charge_for(PRICES["gpt-6-luna"], highest_usage(MESSAGES, 1000, tools=[SEARCH_TOOL]))
    assert guard.reserved == highest.times(3)
    assert guard.reserved.cost > HIGHEST.times(3).cost  # more than without the tool
    # The agent can know before a call what it will reserve, and stop in time.
    assert estimate.reserved == guard.reserved.cost
    assert estimate.expected < estimate.reserved
    assert guard.steps == ["reserve", "settle"]
    assert guard.settled == (Charge(2000, 100, Decimal("0.00017")), False)


async def test_names_of_asked_tools_are_in_log_and_trace_but_never_their_arguments(
    guard: FakeGuard, read_logs: ReadLogs
) -> None:
    langfuse = FakeLangfuse()
    tracer = LLMTracer(langfuse.client, capture_content=False)
    openai = FakeOpenAI(tool_call_answer(("search_documents", '{"query": "private words"}')))

    await make_service(openai, guard, tracer).complete(
        MESSAGES, operation="agent", user_id=USER_ID, tools=[SEARCH_TOOL]
    )

    lines = read_logs()
    (line,) = [line for line in lines if line["event"] == "llm_call_finished"]
    assert line["tools_asked"] == ["search_documents"]
    trace = str(langfuse.read_one())
    assert "search_documents" in trace
    assert "private words" not in trace
    assert "private words" not in str(lines)


async def test_call_without_tools_asks_for_none(guard: FakeGuard, read_logs: ReadLogs) -> None:
    """The normal chat, the judge and the descriptions of images must stay as they were."""
    openai = FakeOpenAI(answer())

    result = await make_service(openai, guard).complete(MESSAGES, operation="chat", user_id=None)

    assert "tools" not in openai.requests[0]
    assert "parallel_tool_calls" not in openai.requests[0]
    assert result.tool_calls == ()
    assert guard.reserved == HIGHEST.times(3)  # the reservation is the one from before Phase 8
    (line,) = [line for line in read_logs() if line["event"] == "llm_call_finished"]
    assert line["tools_asked"] == []


async def test_call_with_fewer_attempts_reserves_less_and_tries_less(guard: FakeGuard) -> None:
    openai = FakeOpenAI(error(500), error(500), answer())
    service = make_service(openai, guard)
    estimate = service.estimate(MESSAGES, 1000, max_attempts=2)

    with pytest.raises(LLMError):
        await service.complete(MESSAGES, operation="agent", user_id=USER_ID, max_attempts=2)

    assert guard.reserved == HIGHEST.times(2)
    assert estimate.reserved == HIGHEST.times(2).cost  # the agent knows it beforehand
    assert len(openai.requests) == 2
    # Both attempts may have been billed, and no more than what was reserved.
    assert guard.settled == (HIGHEST.times(2), True)


async def test_more_attempts_than_the_provider_has_are_not_reserved(guard: FakeGuard) -> None:
    service = make_service(FakeOpenAI(answer()), guard)

    await service.complete(MESSAGES, operation="agent", user_id=USER_ID, max_attempts=9)

    assert guard.reserved == HIGHEST.times(3)
    assert service.estimate(MESSAGES, 1000, max_attempts=9).reserved == HIGHEST.times(3).cost


async def test_output_is_limited_by_default(guard: FakeGuard) -> None:
    openai = FakeOpenAI(answer())

    await make_service(openai, guard).complete(MESSAGES, operation="chat", user_id=None)

    assert openai.requests[0]["max_completion_tokens"] == 1000


async def test_blocked_call_never_reaches_openai(guard: FakeGuard) -> None:
    openai = FakeOpenAI(answer())
    guard.limit_reached = True

    with pytest.raises(DailyLimitError):
        await make_service(openai, guard).complete(MESSAGES, operation="chat", user_id=USER_ID)

    assert openai.requests == []


TIMEOUT = httpx2.ReadTimeout("slow")
SMALL_USAGE = {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}
SMALL = Charge(10, 5, Decimal("0.0000035"))


@pytest.mark.parametrize(
    ("failures", "uncertain"),
    [
        ([], 0),
        ([error(429)], 0),  # refused, so certainly free
        ([TIMEOUT], 1),
        ([error(500)], 1),
        ([error(408)], 1),
        ([httpx2.ConnectError("lost")], 1),
        ([TIMEOUT, error(429)], 1),
        ([error(429), TIMEOUT], 1),
        ([TIMEOUT, error(503)], 2),
    ],
)
async def test_success_after_retries_also_counts_the_attempts_before_it(
    guard: FakeGuard, read_logs: ReadLogs, failures: list[Reply], uncertain: int
) -> None:
    openai = FakeOpenAI(*failures, answer(usage=SMALL_USAGE))

    await make_service(openai, guard).complete(MESSAGES, operation="chat", user_id=USER_ID)

    assert guard.settled == (SMALL.plus(HIGHEST.times(uncertain)), uncertain > 0)
    (line,) = [line for line in read_logs() if line["event"] == "llm_call_finished"]
    assert line["uncertain_attempts"] == uncertain


@pytest.mark.parametrize(
    ("replies", "uncertain"),
    [
        ([error(401)], 0),
        ([error(429, "insufficient_quota")], 0),
        ([error(429)] * 3, 0),
        ([error(500)] * 3, 3),
        ([error(408)] * 3, 3),
        ([TIMEOUT] * 3, 3),
        ([TIMEOUT, error(429), error(429)], 1),
        ([error(500), TIMEOUT, error(429)], 2),
        ([TIMEOUT, error(401)], 1),  # ends with an error that is free by itself
        ([answer(choices=[])], 1),
        ([TIMEOUT, answer(choices=[])], 2),
    ],
)
async def test_failed_call_counts_every_attempt_that_may_be_billed(
    guard: FakeGuard, replies: list[Reply], uncertain: int
) -> None:
    openai = FakeOpenAI(*replies)

    with pytest.raises(LLMError):
        await make_service(openai, guard).complete(MESSAGES, operation="chat", user_id=USER_ID)

    assert len(openai.requests) == len(replies)
    if uncertain:
        assert guard.steps == ["reserve", "settle"]
        assert guard.settled == (HIGHEST.times(uncertain), True)
    else:
        assert guard.steps == ["reserve", "release"]


async def test_unexpected_error_keeps_the_whole_reservation(
    guard: FakeGuard, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fail(*args: object, **kwargs: object) -> None:
        raise RuntimeError("a bug in our code")

    monkeypatch.setattr("app.llm.openai_provider.OpenAIProvider.complete", fail)
    with pytest.raises(RuntimeError):
        await make_service(FakeOpenAI(), guard).complete(
            MESSAGES, operation="chat", user_id=USER_ID
        )

    assert guard.steps == ["reserve"]


OUTCOMES: dict[str, Callable[[], Reply]] = {
    "answer": lambda: answer(usage=SMALL_USAGE),
    "broken answer": lambda: answer(choices=[]),
    "timeout": lambda: httpx2.ReadTimeout("slow"),
    "server error": lambda: error(500),
    "rate limit": lambda: error(429),
    "refused": lambda: error(401),
}


@pytest.mark.parametrize("outcomes", list(product(OUTCOMES, repeat=3)), ids="-".join)
async def test_counted_cost_lies_between_the_highest_bill_and_the_reservation(
    outcomes: tuple[str, ...],
) -> None:
    """Every possible course of three attempts. The bill is worked out separately."""
    guard = FakeGuard()
    openai = FakeOpenAI(*[OUTCOMES[outcome]() for outcome in outcomes])
    with suppress(LLMError):
        await make_service(openai, guard).complete(MESSAGES, operation="chat", user_id=USER_ID)

    highest_bill = Decimal(0)
    for outcome in outcomes[: len(openai.requests)]:
        if outcome == "answer":
            highest_bill += SMALL.cost
        elif outcome in ("broken answer", "timeout", "server error"):
            highest_bill += HIGHEST.cost

    assert guard.reserved is not None
    counted = guard.settled[0].cost if guard.settled else Decimal(0)
    assert counted == highest_bill
    assert counted <= guard.reserved.cost


async def test_prompt_version_is_in_log_and_trace(guard: FakeGuard, read_logs: ReadLogs) -> None:
    langfuse = FakeLangfuse()
    prompt = Prompt("greeting", "v2", "Say hello to $name.")
    service = make_service(
        FakeOpenAI(answer()), guard, LLMTracer(langfuse.client, capture_content=False)
    )

    await service.complete(MESSAGES, operation="chat", user_id=USER_ID, prompt=prompt)

    (line,) = [line for line in read_logs() if line["event"] == "llm_call_finished"]
    assert line["prompt"] == "greeting@v2"
    trace = str(langfuse.read_one())
    assert "greeting@v2" in trace
    assert "Say hello" not in trace


@pytest.mark.parametrize("capture_content", [False, True])
async def test_trace_has_numbers_and_text_only_if_wanted(
    guard: FakeGuard, capture_content: bool
) -> None:
    langfuse = FakeLangfuse()
    tracer = LLMTracer(langfuse.client, capture_content=capture_content)

    with bound_contextvars(request_id="request-1"):
        await make_service(FakeOpenAI(answer()), guard, tracer).complete(
            MESSAGES, operation="chat", user_id=USER_ID
        )

    trace = langfuse.read_one()
    assert trace["name"] == "chat"
    for expected in ("gpt-6-luna", "request-1", str(USER_ID), "0.00017", '"output": 100', "600"):
        assert expected in str(trace)
    assert (PROMPT in str(trace)) is capture_content
    assert (ANSWER in str(trace)) is capture_content


async def test_image_is_reserved_by_its_size_and_not_traced(
    guard: FakeGuard, read_logs: ReadLogs
) -> None:
    """The answer costs 2000 input tokens, more than we expect for such a small image."""
    langfuse = FakeLangfuse()
    tracer = LLMTracer(langfuse.client, capture_content=True)
    messages = [ChatMessage("user", PROMPT, (ImageInput(b"private pixels" * 999, 64, 64),))]

    await make_service(FakeOpenAI(answer()), guard, tracer).complete(
        messages, operation="image", user_id=USER_ID
    )

    assert guard.reserved is not None
    assert guard.reserved.input_tokens == 3 * (len(PROMPT) + 20 + 10)
    assert guard.settled == (Charge(2000, 100, Decimal("0.00017")), False)
    assert "llm_tokens_underestimated" in [line["event"] for line in read_logs()]
    trace = str(langfuse.read_one())
    assert PROMPT in trace
    assert "pixels" not in trace
    assert "cHJpdmF0ZSBwaXhlbHM" not in trace  # the same in Base64


async def test_failed_call_is_traced_without_details(guard: FakeGuard) -> None:
    langfuse = FakeLangfuse()
    tracer = LLMTracer(langfuse.client, capture_content=False)

    with pytest.raises(LLMError):
        await make_service(FakeOpenAI(error(401)), guard, tracer).complete(
            MESSAGES, operation="chat", user_id=USER_ID
        )

    trace = str(langfuse.read_one())
    assert "ERROR" in trace
    assert "LLMError" in trace
    assert PROMPT not in trace
    assert API_KEY not in trace


async def test_cancelled_call_ends_its_trace(guard: FakeGuard) -> None:
    langfuse = FakeLangfuse()
    openai = FakeOpenAI()

    async def wait_forever(request: httpx2.Request) -> httpx2.Response:
        await asyncio.sleep(60)
        raise AssertionError("not cancelled")

    openai.client = openai.client.with_options(
        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(wait_forever))
    )
    service = make_service(openai, guard, LLMTracer(langfuse.client, capture_content=False))
    with pytest.raises(TimeoutError):
        async with asyncio.timeout(0.05):
            await service.complete(MESSAGES, operation="chat", user_id=USER_ID)

    assert "CancelledError" in str(langfuse.read_one())
    assert guard.steps == ["reserve"]  # all three attempts stay reserved


@pytest.mark.parametrize("broken_step", ["Langfuse.start_observation", "LangfuseGeneration.update"])
@pytest.mark.parametrize("call_works", [True, False])
async def test_broken_langfuse_does_not_change_the_outcome(
    guard: FakeGuard,
    read_logs: ReadLogs,
    monkeypatch: pytest.MonkeyPatch,
    broken_step: str,
    call_works: bool,
) -> None:
    def fail(*args: object, **kwargs: object) -> None:
        raise RuntimeError("Langfuse is broken")

    monkeypatch.setattr(f"langfuse.{broken_step}", fail)
    tracer = LLMTracer(FakeLangfuse().client, capture_content=True)
    service = make_service(FakeOpenAI(answer() if call_works else error(400)), guard, tracer)

    if call_works:
        await service.complete(MESSAGES, operation="chat", user_id=USER_ID)
    else:
        with pytest.raises(LLMError):
            await service.complete(MESSAGES, operation="chat", user_id=USER_ID)

    assert guard.steps == ["reserve", "settle" if call_works else "release"]
    assert "llm_trace_failed" in [line["event"] for line in read_logs()]


def test_langfuse_is_used_only_with_keys() -> None:
    settings = get_settings()
    assert create_langfuse_client(settings) is None
    NO_TRACING.close()  # does nothing, but must not fail

    with_keys = settings.model_copy(
        update={"langfuse_public_key": "pk-1", "langfuse_secret_key": SecretStr("sk-1")}
    )
    client = create_langfuse_client(with_keys)
    assert client is not None
    LLMTracer(client, capture_content=False).close()
