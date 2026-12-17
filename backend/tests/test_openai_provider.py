"""Tests for OpenAIProvider: what it sends, what it returns, and when it retries."""

import asyncio
import logging

import httpx2
import pytest
from tenacity import wait_none

from app.core.config import OpenAIModel, get_settings
from app.llm.base import (
    ChatMessage,
    ImageInput,
    LLMError,
    LLMProvider,
    LLMUnavailableError,
    TokenUsage,
)
from app.llm.openai_provider import OpenAIProvider, create_openai_client
from tests.conftest import ReadLogs
from tests.llm_fakes import ANSWER, API_KEY, PROMPT, FakeOpenAI, Reply, answer, error

MESSAGES = [
    ChatMessage("system", "Be brief."),
    ChatMessage("user", PROMPT),
    ChatMessage("assistant", "Earlier answer"),
    ChatMessage("user", "And now?"),
]


async def ask(openai: FakeOpenAI) -> None:
    await openai.provider().complete(MESSAGES, max_output_tokens=50)


async def test_answer_and_tokens_are_returned() -> None:
    provider: LLMProvider = FakeOpenAI(answer()).provider()

    result = await provider.complete(MESSAGES, max_output_tokens=50)

    assert result.text == ANSWER
    assert result.finish_reason == "stop"
    assert result.usage == TokenUsage(2000, 100, cached_tokens=1000, cache_write_tokens=400)


@pytest.mark.parametrize(
    ("model", "extra"),
    [("gpt-6-luna", {"reasoning_effort": "none"}), ("gpt-4o-mini", {})],
)
async def test_request_fits_the_model(model: OpenAIModel, extra: dict[str, str]) -> None:
    openai = FakeOpenAI(answer())

    await openai.provider(model).complete(MESSAGES, max_output_tokens=50)

    assert openai.requests == [
        {
            "model": model,
            "messages": [{"role": m.role, "content": m.content} for m in MESSAGES],
            "max_completion_tokens": 50,
            **extra,
        }
    ]


async def test_image_is_sent_inside_the_request() -> None:
    openai = FakeOpenAI(answer(), answer())
    image = ImageInput(b"pixels", 64, 48)

    for text in ("", "What is this?"):
        await openai.provider().complete(
            [ChatMessage("user", text, (image,))], max_output_tokens=50
        )

    part = {
        "type": "image_url",
        "image_url": {"url": "data:image/jpeg;base64,cGl4ZWxz", "detail": "high"},
    }
    assert [request["messages"] for request in openai.requests] == [
        [{"role": "user", "content": [part]}],
        [{"role": "user", "content": [{"type": "text", "text": "What is this?"}, part]}],
    ]


@pytest.mark.parametrize(
    "failure",
    [
        error(429, "rate_limit_exceeded"),
        error(408),
        error(409),
        error(500),
        error(503),
        httpx2.ConnectError("no network"),
        httpx2.ReadTimeout("too slow"),
    ],
)
async def test_temporary_problem_is_retried(failure: Reply) -> None:
    openai = FakeOpenAI(failure, failure, answer())

    await ask(openai)

    assert len(openai.requests) == 3


async def test_retrying_stops_after_three_attempts() -> None:
    openai = FakeOpenAI(*[error(500) for _ in range(5)])

    with pytest.raises(LLMUnavailableError) as raised:
        await ask(openai)

    assert len(openai.requests) == 3
    assert (raised.value.status_code, raised.value.code) == (503, "llm_unavailable")
    assert raised.value.__cause__ is None  # see the test about logs below


@pytest.mark.parametrize(
    "failure",
    [
        error(400),
        error(401, "invalid_api_key"),
        error(403),
        error(404, "model_not_found"),
        error(429, "insufficient_quota"),  # no credit left
    ],
)
async def test_permanent_problem_is_not_retried(failure: Reply) -> None:
    openai = FakeOpenAI(failure)

    with pytest.raises(LLMError) as raised:
        await ask(openai)

    assert len(openai.requests) == 1
    assert (raised.value.status_code, raised.value.code) == (502, "llm_error")


async def test_slow_attempt_is_cut_off_and_retried() -> None:
    attempts = 0

    async def never_answer(request: httpx2.Request) -> httpx2.Response:
        nonlocal attempts
        attempts += 1
        await asyncio.sleep(3)
        raise AssertionError("not cut off")

    client = create_openai_client(get_settings()).with_options(
        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(never_answer))
    )
    provider = OpenAIProvider(client, "gpt-6-luna", attempt_timeout=0.3, wait=wait_none())

    with pytest.raises(LLMUnavailableError):
        await provider.complete(MESSAGES, max_output_tokens=50)
    assert attempts == 3


async def test_sdk_does_not_retry_on_its_own() -> None:
    assert create_openai_client(get_settings()).max_retries == 0


async def test_refusal_is_returned_as_text() -> None:
    message = {"role": "assistant", "content": None, "refusal": "I cannot help with that."}
    choice = {"index": 0, "finish_reason": "stop", "message": message}

    result = await (
        FakeOpenAI(answer(choices=[choice])).provider().complete(MESSAGES, max_output_tokens=50)
    )

    assert result.text == "I cannot help with that."


async def test_missing_token_details_count_as_zero() -> None:
    usage = {"prompt_tokens": 5, "completion_tokens": 2, "total_tokens": 7}

    result = await FakeOpenAI(answer(usage=usage)).provider().complete([], max_output_tokens=50)

    assert result.usage == TokenUsage(5, 2)


@pytest.mark.parametrize("broken", [{"choices": []}, {"usage": None}])
async def test_broken_reply_is_an_error(broken: dict[str, object]) -> None:
    with pytest.raises(LLMError):
        await ask(FakeOpenAI(answer(**broken)))


async def test_logs_and_errors_hold_no_key_or_prompt_even_at_debug(read_logs: ReadLogs) -> None:
    logging.getLogger().setLevel("DEBUG")
    openai = FakeOpenAI(error(500), error(401, "invalid_api_key"), answer())

    with pytest.raises(LLMError) as raised:
        await ask(openai)
    await ask(openai)

    lines = read_logs()
    events = {line["event"]: line for line in lines}
    assert events["llm_call_retried"]["status"] == 500
    assert events["llm_call_failed"]["error_code"] == "invalid_api_key"
    # A traceback would not show the original error, which quotes private details.
    assert raised.value.__cause__ is None
    assert raised.value.__suppress_context__
    for secret in (API_KEY, PROMPT, ANSWER):
        assert secret not in str(lines)
        assert secret not in raised.value.message


def test_private_text_is_not_in_repr() -> None:
    message = ChatMessage("user", PROMPT, (ImageInput(b"private pixels", 1, 1),))
    assert PROMPT not in repr(message)
    assert "pixels" not in repr(message)
