"""Tests for OpenAIProvider: what it sends, what it returns, and when it retries."""

import asyncio
import logging
from collections.abc import Callable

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
    ToolCall,
)
from app.llm.openai_provider import OpenAIProvider, create_openai_client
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


# --- Tools (Phase 8). test_request_fits_the_model proves that nothing changes without them.


async def test_tools_are_described_to_the_model_and_it_may_ask_for_one_at_a_time() -> None:
    openai = FakeOpenAI(answer())

    result = await openai.provider().complete(MESSAGES, max_output_tokens=50, tools=[SEARCH_TOOL])

    [request] = openai.requests
    assert request["tools"] == [
        {
            "type": "function",
            "function": {
                "name": "search_documents",
                "description": SEARCH_TOOL.description,
                "parameters": SEARCH_TOOL.parameters,
            },
        }
    ]
    assert request["parallel_tool_calls"] is False
    assert "tool_choice" not in request  # the model decides if it needs a tool
    assert request["reasoning_effort"] == "none"  # Luna can only call tools without reasoning
    assert (result.text, result.tool_calls) == (ANSWER, ())  # it may also just answer


async def test_what_the_model_asks_for_is_returned_and_nothing_is_run() -> None:
    openai = FakeOpenAI(tool_call_answer(("search_documents", '{"query": "notice period"}')))

    result = await openai.provider().complete(MESSAGES, max_output_tokens=50, tools=[SEARCH_TOOL])

    assert result.tool_calls == (
        ToolCall("call_1", "search_documents", '{"query": "notice period"}'),
    )
    assert (result.text, result.finish_reason) == ("", "tool_calls")
    assert result.usage.input_tokens == 2000  # a request for a tool is paid like an answer
    assert len(openai.requests) == 1


async def test_arguments_are_passed_on_as_the_model_wrote_them_even_if_they_are_broken() -> None:
    """The provider does not judge them. The agent must check them before it runs a tool."""
    openai = FakeOpenAI(tool_call_answer(("delete_everything", '{"query": '), ("b", "{}")))

    result = await openai.provider().complete(MESSAGES, max_output_tokens=50, tools=[SEARCH_TOOL])

    assert [(call.id, call.name, call.arguments) for call in result.tool_calls] == [
        ("call_1", "delete_everything", '{"query": '),
        ("call_2", "b", "{}"),
    ]


async def test_call_of_a_kind_that_we_never_offer_is_left_out() -> None:
    openai = FakeOpenAI(tool_call_answer(("shell", "rm -rf /"), kind="custom"))

    result = await openai.provider().complete(MESSAGES, max_output_tokens=50, tools=[SEARCH_TOOL])

    assert result.tool_calls == ()


async def test_earlier_call_and_its_result_are_sent_back_in_the_format_of_openai() -> None:
    openai = FakeOpenAI(answer())
    call = ToolCall("call_1", "search_documents", '{"query": "notice"}')
    messages = [
        ChatMessage("user", "How long is the notice period?"),
        ChatMessage("assistant", "", tool_calls=(call,)),
        ChatMessage("tool", '{"passages": []}', tool_call_id="call_1"),
    ]

    await openai.provider().complete(messages, max_output_tokens=50, tools=[SEARCH_TOOL])

    assert openai.requests[0]["messages"][1:] == [
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "call_1",
                    "type": "function",
                    "function": {"name": "search_documents", "arguments": '{"query": "notice"}'},
                }
            ],
        },
        {"role": "tool", "tool_call_id": "call_1", "content": '{"passages": []}'},
    ]


@pytest.mark.parametrize(
    "wrong",
    [
        lambda: ChatMessage("tool", "result"),  # a result must say which call it answers
        lambda: ChatMessage("user", "Hello", tool_call_id="call_1"),
        lambda: ChatMessage("user", "Hello", tool_calls=(ToolCall("call_1", "a", "{}"),)),
    ],
)
def test_message_with_a_wrong_combination_of_fields_is_refused(wrong: Callable[[], object]) -> None:
    with pytest.raises(ValueError, match="role"):
        wrong()


def test_arguments_of_a_call_are_not_in_repr() -> None:
    call = ToolCall("call_1", "search_documents", '{"query": "private words"}')

    assert "private words" not in repr(call)
    assert "private words" not in repr(ChatMessage("assistant", "", tool_calls=(call,)))


# --- Fewer attempts for one call (Phase 8)


@pytest.mark.parametrize(("wanted", "made"), [(None, 3), (2, 2), (1, 1), (7, 3)])
async def test_caller_can_lower_the_number_of_attempts_but_never_raise_it(
    wanted: int | None, made: int
) -> None:
    openai = FakeOpenAI(error(500), error(500), error(500), answer())

    with pytest.raises(LLMUnavailableError) as failed:
        await openai.provider().complete(MESSAGES, max_output_tokens=50, max_attempts=wanted)

    assert len(openai.requests) == made
    assert failed.value.uncertain_attempts == made


async def test_call_without_an_attempt_is_a_mistake_in_our_code() -> None:
    openai = FakeOpenAI(answer())

    with pytest.raises(ValueError, match="at least one attempt"):
        await openai.provider().complete(MESSAGES, max_output_tokens=50, max_attempts=0)

    assert openai.requests == []
