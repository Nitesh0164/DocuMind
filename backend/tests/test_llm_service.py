"""Tests for LLMService and its tracing. OpenAI, Langfuse and PostgreSQL are fakes."""

import asyncio
from decimal import Decimal
from typing import Any
from uuid import uuid4

import httpx2
import pytest
from langfuse import Langfuse
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from structlog.contextvars import bound_contextvars

from app.core.config import get_settings
from app.llm.base import ChatMessage, LLMError
from app.llm.tracing import LLMTracer, create_langfuse_client
from app.models import UsageLog
from app.services.llm import LLMService
from tests.conftest import ReadLogs
from tests.llm_fakes import ANSWER, API_KEY, PROMPT, FakeOpenAI, answer, error

MESSAGES = [ChatMessage("user", PROMPT)]
USER_ID = uuid4()
NO_TRACING = LLMTracer(None, capture_content=False)


class FakeSession(AsyncSession):
    """Counts as saved only what was committed."""

    saved: list[UsageLog]
    broken = False

    def add(self, instance: object, _warn: bool = True) -> None:
        assert isinstance(instance, UsageLog)
        self.waiting = instance

    async def flush(self, objects: object = None) -> None:
        if self.broken:
            raise ConnectionError("database is down")

    async def commit(self) -> None:
        self.saved.append(self.waiting)


@pytest.fixture
def session_type() -> type[FakeSession]:
    return type("Session", (FakeSession,), {"saved": []})


def make_service(
    openai: FakeOpenAI, session_type: type[FakeSession], tracer: LLMTracer = NO_TRACING
) -> LLMService:
    return LLMService(openai.provider(), tracer, async_sessionmaker(class_=session_type))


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


async def test_call_is_saved_with_tokens_cost_and_request_id(
    session_type: type[FakeSession],
) -> None:
    service = make_service(FakeOpenAI(answer()), session_type)

    with bound_contextvars(request_id="request-1"):
        result = await service.complete(MESSAGES, operation="chat", user_id=USER_ID)

    assert result.text == ANSWER
    (row,) = session_type.saved
    assert (row.user_id, row.operation, row.request_id) == (USER_ID, "chat", "request-1")
    assert (row.provider, row.model) == ("openai", "gpt-6-luna")
    assert (row.input_tokens, row.output_tokens) == (2000, 100)
    assert row.cost_usd == Decimal("0.00017")
    assert row.latency_ms >= 0


async def test_output_is_limited_by_default(session_type: type[FakeSession]) -> None:
    openai = FakeOpenAI(answer())

    await make_service(openai, session_type).complete(MESSAGES, operation="chat", user_id=None)

    assert openai.requests[0]["max_completion_tokens"] == 1000


async def test_failed_call_saves_no_row(session_type: type[FakeSession]) -> None:
    with pytest.raises(LLMError):
        await make_service(FakeOpenAI(error(400)), session_type).complete(
            MESSAGES, operation="chat", user_id=USER_ID
        )

    assert session_type.saved == []


async def test_answer_is_returned_even_if_saving_fails(
    session_type: type[FakeSession], read_logs: ReadLogs
) -> None:
    session_type.broken = True

    result = await make_service(FakeOpenAI(answer()), session_type).complete(
        MESSAGES, operation="chat", user_id=USER_ID
    )

    assert result.text == ANSWER
    lines = read_logs()
    assert "usage_not_saved" in [line["event"] for line in lines]
    assert PROMPT not in str(lines)
    assert ANSWER not in str(lines)


@pytest.mark.parametrize("capture_content", [False, True])
async def test_trace_has_numbers_and_text_only_if_wanted(
    session_type: type[FakeSession], capture_content: bool
) -> None:
    langfuse = FakeLangfuse()
    tracer = LLMTracer(langfuse.client, capture_content=capture_content)

    with bound_contextvars(request_id="request-1"):
        await make_service(FakeOpenAI(answer()), session_type, tracer).complete(
            MESSAGES, operation="chat", user_id=USER_ID
        )

    trace = langfuse.read_one()
    assert trace["name"] == "chat"
    for expected in ("gpt-6-luna", "request-1", str(USER_ID), "0.00017", '"output": 100', "600"):
        assert expected in str(trace)
    assert (PROMPT in str(trace)) is capture_content
    assert (ANSWER in str(trace)) is capture_content


async def test_failed_call_is_traced_without_details(session_type: type[FakeSession]) -> None:
    langfuse = FakeLangfuse()
    tracer = LLMTracer(langfuse.client, capture_content=False)

    with pytest.raises(LLMError):
        await make_service(FakeOpenAI(error(401)), session_type, tracer).complete(
            MESSAGES, operation="chat", user_id=USER_ID
        )

    trace = str(langfuse.read_one())
    assert "ERROR" in trace
    assert "LLMError" in trace
    assert PROMPT not in trace
    assert API_KEY not in trace


async def test_cancelled_call_ends_its_trace(session_type: type[FakeSession]) -> None:
    langfuse = FakeLangfuse()
    openai = FakeOpenAI()

    async def wait_forever(request: httpx2.Request) -> httpx2.Response:
        await asyncio.sleep(60)
        raise AssertionError("not cancelled")

    openai.client = openai.client.with_options(
        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(wait_forever))
    )
    service = make_service(openai, session_type, LLMTracer(langfuse.client, capture_content=False))
    with pytest.raises(TimeoutError):
        async with asyncio.timeout(0.05):
            await service.complete(MESSAGES, operation="chat", user_id=USER_ID)

    assert "CancelledError" in str(langfuse.read_one())


@pytest.mark.parametrize("broken_step", ["Langfuse.start_observation", "LangfuseGeneration.update"])
@pytest.mark.parametrize("call_works", [True, False])
async def test_broken_langfuse_does_not_change_the_outcome(
    session_type: type[FakeSession],
    read_logs: ReadLogs,
    monkeypatch: pytest.MonkeyPatch,
    broken_step: str,
    call_works: bool,
) -> None:
    def fail(*args: object, **kwargs: object) -> None:
        raise RuntimeError("Langfuse is broken")

    monkeypatch.setattr(f"langfuse.{broken_step}", fail)
    tracer = LLMTracer(FakeLangfuse().client, capture_content=True)
    service = make_service(FakeOpenAI(answer() if call_works else error(400)), session_type, tracer)

    if call_works:
        await service.complete(MESSAGES, operation="chat", user_id=USER_ID)
    else:
        with pytest.raises(LLMError):
            await service.complete(MESSAGES, operation="chat", user_id=USER_ID)

    assert len(session_type.saved) == int(call_works)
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
