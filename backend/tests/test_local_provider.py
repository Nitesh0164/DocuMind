"""Tests for LocalProvider: what it sends, its limits, and that it never asks OpenAI.

llama-server is the fake OpenAI server of the other tests: both speak the same API.
"""

import asyncio
from contextlib import aclosing
from dataclasses import astuple
from decimal import Decimal
from uuid import uuid4

import httpx2
import pytest
from pydantic import HttpUrl

from app.core.config import get_settings
from app.llm.base import (
    ChatMessage,
    ImageInput,
    LLMError,
    LLMProvider,
    LLMUnavailableError,
    StreamFinished,
    StreamStarted,
    TokenUsage,
)
from app.llm.local_provider import MAX_OUTPUT_TOKENS, LocalProvider, create_local_client
from app.llm.prompts import Prompt
from app.services.llm import LLMService
from tests.llm_fakes import (
    ANSWER,
    PROMPT,
    SEARCH_TOOL,
    FakeOpenAI,
    Reply,
    StreamedAnswer,
    answer,
    error,
)
from tests.test_llm_service import NO_TRACING, FakeGuard

MODEL = "documind-test"
MESSAGES = [ChatMessage("system", "Be brief."), ChatMessage("user", PROMPT)]
# llama-server counts tokens, but knows no cache.
LLAMA_USAGE = {"prompt_tokens": 900, "completion_tokens": 30, "total_tokens": 930}


def local(
    server: FakeOpenAI, *, timeout: float = 5, max_concurrent: int = 1, queue_timeout: float = 5
) -> LocalProvider:
    return LocalProvider(
        server.client,
        MODEL,
        timeout=timeout,
        max_concurrent=max_concurrent,
        queue_timeout=queue_timeout,
    )


async def test_answer_and_tokens_are_returned() -> None:
    provider: LLMProvider = local(FakeOpenAI(answer(usage=LLAMA_USAGE)))

    result = await provider.complete(MESSAGES, max_output_tokens=50)

    assert result.text == ANSWER
    assert result.usage == TokenUsage(900, 30)
    assert (provider.name, provider.model) == ("local", MODEL)


@pytest.mark.parametrize(("asked", "sent"), [(50, 50), (1000, MAX_OUTPUT_TOKENS)])
async def test_request_fits_llama_server(asked: int, sent: int) -> None:
    server = FakeOpenAI(answer())

    await local(server).complete(MESSAGES, max_output_tokens=asked)

    assert server.requests == [
        {
            "model": MODEL,
            "messages": [{"role": m.role, "content": m.content} for m in MESSAGES],
            "max_tokens": sent,  # never more than the model was trained and tested with
            "temperature": 0,
        }
    ]


def test_it_is_free_and_asks_once() -> None:
    provider = local(FakeOpenAI())

    assert set(astuple(provider.price)) == {Decimal(0)}
    assert provider.max_attempts == 1


def test_images_are_refused() -> None:
    provider = local(FakeOpenAI())

    for count in (provider.highest_image_tokens, provider.expected_image_tokens):
        with pytest.raises(LLMError):
            count(ImageInput(b"pixels", 64, 48))


async def test_tools_are_refused_before_anything_is_sent() -> None:
    """The model was never trained or tested with tools. The agent uses the default model."""
    llama = FakeOpenAI()

    with pytest.raises(LLMError, match="cannot use tools") as refused:
        await local(llama).complete(MESSAGES, max_output_tokens=50, tools=[SEARCH_TOOL])

    assert refused.value.uncertain_attempts == 0  # so the cost guard keeps nothing reserved
    assert llama.requests == []


@pytest.mark.parametrize(
    ("reply", "kind"),
    [
        (error(503), LLMUnavailableError),  # the model is still loading
        (httpx2.ConnectError("refused"), LLMUnavailableError),  # llama-server is not running
        (error(400), LLMError),  # for example: the prompt is longer than the context
    ],
)
async def test_a_failed_call_is_an_error_and_is_not_repeated(
    reply: Reply, kind: type[LLMError]
) -> None:
    server = FakeOpenAI(reply, answer())  # a second attempt would get an answer

    with pytest.raises(kind) as raised:
        await local(server).complete(MESSAGES, max_output_tokens=50)

    assert type(raised.value) is kind
    assert len(server.requests) == 1


async def test_slow_answer_is_stopped() -> None:
    server = FakeOpenAI(answer())
    server.may_answer.clear()

    with pytest.raises(LLMUnavailableError):
        await local(server, timeout=0.05).complete(MESSAGES, max_output_tokens=50)

    assert len(server.requests) == 1


async def test_only_one_answer_at_a_time() -> None:
    server = FakeOpenAI(answer(), answer())
    server.may_answer.clear()
    provider = local(server)

    calls = [
        asyncio.create_task(provider.complete(MESSAGES, max_output_tokens=50)) for _ in range(2)
    ]
    await server.arrived.acquire()
    await asyncio.sleep(0.05)

    assert len(server.requests) == 1  # the second waits here, and not inside llama-server
    server.may_answer.set()
    assert [result.text for result in await asyncio.gather(*calls)] == [ANSWER, ANSWER]
    assert len(server.requests) == 2


async def test_busy_model_is_an_error_and_not_a_long_wait() -> None:
    server = FakeOpenAI(answer())
    server.may_answer.clear()
    provider = local(server, queue_timeout=0.05)
    first = asyncio.create_task(provider.complete(MESSAGES, max_output_tokens=50))
    await server.arrived.acquire()

    with pytest.raises(LLMUnavailableError, match="busy") as raised:
        await provider.complete(MESSAGES, max_output_tokens=50)

    assert raised.value.uncertain_attempts == 0
    assert len(server.requests) == 1  # the second call never reached the model
    server.may_answer.set()
    assert (await first).text == ANSWER


async def test_stream_gives_pieces_and_then_frees_its_place() -> None:
    server = FakeOpenAI(StreamedAnswer("Cats", " [1].").response(), answer())
    provider = local(server)

    events = [event async for event in provider.stream(MESSAGES, max_output_tokens=50)]

    assert events[0] == StreamStarted(0)
    assert events[1:-1] == ["Cats", " [1]."]
    assert isinstance(events[-1], StreamFinished)
    assert server.requests[0]["stream_options"] == {"include_usage": True}
    assert (server.requests[0]["temperature"], server.requests[0]["max_tokens"]) == (0, 50)
    assert (await provider.complete(MESSAGES, max_output_tokens=50)).text == ANSWER


async def test_reader_who_leaves_frees_the_place() -> None:
    streamed = StreamedAnswer("Cats", " sleep", pause_after=1)
    server = FakeOpenAI(streamed.response(), answer())
    provider = local(server, queue_timeout=0.05)

    stream = provider.stream(MESSAGES, max_output_tokens=50)
    async with aclosing(stream):
        async for event in stream:
            if event == "Cats":
                break

    assert streamed.closed  # llama-server stops writing
    assert (await provider.complete(MESSAGES, max_output_tokens=50)).text == ANSWER


async def test_stream_that_stops_is_an_error() -> None:
    server = FakeOpenAI(StreamedAnswer("Cats", " sleep", pause_after=1).response())
    pieces = []

    with pytest.raises(LLMUnavailableError):
        async for event in local(server, timeout=0.05).stream(MESSAGES, max_output_tokens=50):
            pieces.append(event)

    assert pieces == [StreamStarted(0), "Cats"]


async def test_the_usage_row_says_local_and_costs_nothing() -> None:
    guard = FakeGuard()
    server = FakeOpenAI(answer(usage=LLAMA_USAGE))
    service = LLMService(local(server), NO_TRACING, guard)

    await service.complete(
        MESSAGES, operation="chat", user_id=uuid4(), prompt=Prompt("test", "1", "x")
    )

    assert guard.reserved is not None
    assert guard.reserved.cost == 0
    assert guard.settled is not None
    charge, is_estimate = guard.settled
    assert (charge.cost, charge.input_tokens, charge.output_tokens) == (Decimal(0), 900, 30)
    assert not is_estimate


def test_the_client_talks_to_the_local_address_without_the_key_of_openai() -> None:
    settings = get_settings().model_copy(
        update={"local_model_url": HttpUrl("http://127.0.0.1:9999")}
    )

    client = create_local_client(settings)

    assert str(client.base_url) == "http://127.0.0.1:9999/v1/"
    assert client.api_key != settings.openai_api_key.get_secret_value()
    assert client.max_retries == 0


def test_the_local_model_is_off_unless_it_is_switched_on() -> None:
    assert get_settings().local_model_enabled is False
    assert get_settings().openai_model == "gpt-6-luna"
