"""Asks OpenAI's chat models. It knows nothing about users, costs or the database."""

import asyncio
from base64 import b64encode
from collections import deque
from collections.abc import AsyncGenerator, Awaitable, Callable, Sequence
from http import HTTPStatus
from typing import TypeVar

from openai import (
    APIConnectionError,
    APIStatusError,
    AsyncOpenAI,
    AsyncStream,
    Omit,
    OpenAIError,
    RateLimitError,
    omit,
)
from openai.types import CompletionUsage
from openai.types.chat import (
    ChatCompletion,
    ChatCompletionChunk,
    ChatCompletionContentPartImageParam,
    ChatCompletionContentPartParam,
    ChatCompletionFunctionToolParam,
    ChatCompletionMessageFunctionToolCall,
    ChatCompletionMessageFunctionToolCallParam,
    ChatCompletionMessageParam,
)
from openai.types.shared import ReasoningEffort
from tenacity import (
    AsyncRetrying,
    RetryCallState,
    retry_if_exception,
    stop_after_attempt,
    wait_random_exponential,
)
from tenacity.wait import wait_base

from app.core.config import OpenAIModel, Settings
from app.core.logging import get_logger
from app.llm.base import (
    ChatMessage,
    ImageInput,
    LLMError,
    LLMResult,
    LLMUnavailableError,
    Price,
    StreamFinished,
    StreamStarted,
    TokenUsage,
    ToolCall,
    ToolSpec,
)
from app.llm.pricing import EXPECTED_IMAGE_TOKENS, HIGHEST_IMAGE_TOKENS, PRICES

MAX_ATTEMPTS = 3
ATTEMPT_TIMEOUT_SECONDS = 30.0  # for a stream: until the first text
STREAM_TIMEOUT_SECONDS = 60.0  # from the first text to the end
# Random, so that many waiting requests do not all come back at the same moment.
DEFAULT_WAIT = wait_random_exponential(multiplier=1, max=8)

# Luna "thinks" before it answers unless told not to, and those hidden tokens are paid.
# gpt-4o-mini cannot do this and refuses the option, so there it is left out.
_REASONING: dict[OpenAIModel, ReasoningEffort | Omit] = {
    "gpt-6-luna": "none",
    "gpt-4o-mini": omit,
}

logger = get_logger(__name__)

T = TypeVar("T")


def create_openai_client(settings: Settings) -> AsyncOpenAI:
    return AsyncOpenAI(
        api_key=settings.openai_api_key.get_secret_value(),
        # We retry ourselves. Both together would multiply the number of paid attempts.
        max_retries=0,
    )


def is_retryable(error: BaseException) -> bool:
    """Could the same request succeed a moment later?"""
    if isinstance(error, RateLimitError):
        # 429 also means "no credit left", and waiting does not bring new credit.
        return error.code != "insufficient_quota"
    if isinstance(error, APIStatusError):
        return error.status_code in (408, 409) or error.status_code >= 500
    return isinstance(error, APIConnectionError | TimeoutError)


def _may_be_billed(error: BaseException) -> bool:
    """Only a 4xx status proves that OpenAI did no work. 408 is a timeout on its side."""
    return not (
        isinstance(error, APIStatusError)
        and 400 <= error.status_code < 500
        and error.status_code != HTTPStatus.REQUEST_TIMEOUT
    )


def _describe(error: BaseException | None) -> dict[str, object]:
    """Details for the log. Not the message: it can quote a part of the API key."""
    details: dict[str, object] = {"error_type": type(error).__name__}
    if isinstance(error, APIStatusError):
        details |= {
            "status": error.status_code,
            "error_code": error.code,
            "openai_request_id": error.request_id,
        }
    return details


def _log_retry(state: RetryCallState) -> None:
    error = state.outcome.exception() if state.outcome else None
    logger.warning("llm_call_retried", attempt=state.attempt_number, **_describe(error))


def allowed_attempts(own: int, wanted: int | None) -> int:
    """How often one call may ask. A caller can ask for fewer attempts, but never for more.

    The cost guard reserves money for exactly this number, so both must use this function.
    """
    if wanted is None:
        return own
    if wanted < 1:
        raise ValueError("A call needs at least one attempt")
    return min(own, wanted)


async def ask_with_retries(
    ask_once: Callable[[], Awaitable[T]],
    *,
    model: str,
    attempt_timeout: float,
    wait: wait_base,
    attempts: int = MAX_ATTEMPTS,
) -> tuple[T, int]:
    """Return the answer, and how many attempts failed but may still be billed.

    Raises LLMError with that number if no attempt worked. This is the only place that
    repeats a paid request, so the cost guard can rely on MAX_ATTEMPTS.
    """
    retrying = AsyncRetrying(
        retry=retry_if_exception(is_retryable),
        stop=stop_after_attempt(attempts),
        wait=wait,
        before_sleep=_log_retry,
        reraise=True,  # the original error, not tenacity's own
    )
    uncertain_attempts = 0

    async def attempt() -> T:
        nonlocal uncertain_attempts
        try:
            # The SDK's own timeout only limits each pause between bytes. This one limits
            # the whole attempt.
            async with asyncio.timeout(attempt_timeout):
                return await ask_once()
        except Exception as error:
            if _may_be_billed(error):
                uncertain_attempts += 1
            raise

    try:
        return await retrying(attempt), uncertain_attempts
    except (OpenAIError, TimeoutError) as error:
        logger.error("llm_call_failed", model=model, **_describe(error))
        # "from None" drops the original error, whose text can contain private details.
        if is_retryable(error):
            raise LLMUnavailableError(
                "The AI model is not reachable right now. Please try again later.",
                uncertain_attempts=uncertain_attempts,
            ) from None
        raise LLMError(
            "The AI model could not answer. Please try again later.",
            uncertain_attempts=uncertain_attempts,
        ) from None


def _to_image_part(image: ImageInput) -> ChatCompletionContentPartImageParam:
    data = b64encode(image.jpeg).decode()
    return {
        "type": "image_url",
        # Inside the request, so the image is never on a public address. "high" has an upper
        # limit of its own, unlike the default.
        "image_url": {"url": f"data:image/jpeg;base64,{data}", "detail": "high"},
    }


def _to_tool(tool: ToolSpec) -> ChatCompletionFunctionToolParam:
    return {
        "type": "function",
        "function": {
            "name": tool.name,
            "description": tool.description,
            "parameters": dict(tool.parameters),
        },
    }


def _to_tool_call(call: ToolCall) -> ChatCompletionMessageFunctionToolCallParam:
    return {
        "id": call.id,
        "type": "function",
        "function": {"name": call.name, "arguments": call.arguments},
    }


def _to_openai(message: ChatMessage) -> ChatCompletionMessageParam:
    # Written out per role, because the SDK has a separate type for each.
    match message.role:
        case "system":
            return {"role": "system", "content": message.content}
        case "user" if message.images:
            parts: list[ChatCompletionContentPartParam] = []
            if message.content:
                parts.append({"type": "text", "text": message.content})
            parts += [_to_image_part(image) for image in message.images]
            return {"role": "user", "content": parts}
        case "user":
            return {"role": "user", "content": message.content}
        case "assistant" if message.tool_calls:
            # The model must see its own earlier calls, or it cannot place their results.
            return {
                "role": "assistant",
                "content": message.content or None,  # it often writes no text with a call
                "tool_calls": [_to_tool_call(call) for call in message.tool_calls],
            }
        case "assistant":
            return {"role": "assistant", "content": message.content}
        case "tool":
            return {
                "role": "tool",
                "tool_call_id": message.tool_call_id or "",  # ChatMessage has checked it
                "content": message.content,
            }


def _to_usage(usage: CompletionUsage) -> TokenUsage:
    details = usage.prompt_tokens_details
    return TokenUsage(
        input_tokens=usage.prompt_tokens,
        output_tokens=usage.completion_tokens,
        cached_tokens=(details.cached_tokens or 0) if details else 0,
        cache_write_tokens=(details.cache_write_tokens or 0) if details else 0,
    )


def _text_of(chunk: ChatCompletionChunk) -> str:
    if not chunk.choices:
        return ""  # the last chunk has only the usage
    delta = chunk.choices[0].delta
    return delta.content or delta.refusal or ""


def _to_result(completion: ChatCompletion, uncertain_attempts: int) -> LLMResult:
    if not completion.choices or completion.usage is None:
        logger.error("llm_answer_incomplete", completion_id=completion.id)
        raise LLMError(
            "The AI model could not answer. Please try again later.",
            uncertain_attempts=uncertain_attempts + 1,  # this one was certainly processed
        )
    choice = completion.choices[0]
    return LLMResult(
        # A refusal comes in its own field. Text can also be missing if the limit was hit,
        # or if the model asks for a tool.
        text=choice.message.content or choice.message.refusal or "",
        usage=_to_usage(completion.usage),
        finish_reason=choice.finish_reason,
        uncertain_attempts=uncertain_attempts,
        # Only calls of functions: that is the only kind of tool that we offer.
        tool_calls=tuple(
            ToolCall(call.id, call.function.name, call.function.arguments)
            for call in choice.message.tool_calls or []
            if isinstance(call, ChatCompletionMessageFunctionToolCall)
        ),
    )


class ChatCompletionsProvider:
    """Asks a server that speaks OpenAI's Chat Completions API: OpenAI itself, or llama-server.

    Retries, time limits and the handling of a stream are the same for both. A subclass says
    how one request looks, what it costs and what an image needs.
    """

    def __init__(
        self,
        client: AsyncOpenAI,
        model: str,
        *,
        attempt_timeout: float,
        stream_timeout: float,
        wait: wait_base,
        attempts: int = MAX_ATTEMPTS,
    ) -> None:
        self._client = client
        self._model = model
        self._attempt_timeout = attempt_timeout
        self._stream_timeout = stream_timeout
        self._wait = wait
        self._attempts = attempts

    @property
    def model(self) -> str:
        return self._model

    @property
    def max_attempts(self) -> int:
        return self._attempts

    async def _ask_once(
        self, messages: Sequence[ChatMessage], max_output_tokens: int, tools: Sequence[ToolSpec]
    ) -> ChatCompletion:
        raise NotImplementedError

    async def _start_stream(
        self, messages: Sequence[ChatMessage], max_output_tokens: int
    ) -> AsyncStream[ChatCompletionChunk]:
        raise NotImplementedError

    async def complete(
        self,
        messages: Sequence[ChatMessage],
        *,
        max_output_tokens: int,
        tools: Sequence[ToolSpec] = (),
        max_attempts: int | None = None,
    ) -> LLMResult:
        completion, uncertain_attempts = await ask_with_retries(
            lambda: self._ask_once(messages, max_output_tokens, tools),
            model=self._model,
            attempt_timeout=self._attempt_timeout,
            wait=self._wait,
            attempts=allowed_attempts(self._attempts, max_attempts),
        )
        return _to_result(completion, uncertain_attempts)

    async def stream(
        self, messages: Sequence[ChatMessage], *, max_output_tokens: int
    ) -> AsyncGenerator[StreamStarted | str | StreamFinished]:
        # Only this part is repeated. Once the user may have seen text, starting again would
        # show it twice.
        (stream, first_chunks), uncertain_attempts = await ask_with_retries(
            lambda: self._open_stream(messages, max_output_tokens),
            model=self._model,
            attempt_timeout=self._attempt_timeout,
            wait=self._wait,
            attempts=self._attempts,
        )
        finish_reason: str | None = None
        usage: TokenUsage | None = None
        waiting = deque(first_chunks)
        deadline = asyncio.get_running_loop().time() + self._stream_timeout
        try:
            yield StreamStarted(uncertain_attempts)
            while True:
                if waiting:
                    chunk: ChatCompletionChunk | None = waiting.popleft()
                else:
                    async with asyncio.timeout_at(deadline):
                        chunk = await anext(stream, None)
                if chunk is None:
                    break
                if chunk.usage:
                    usage = _to_usage(chunk.usage)
                if chunk.choices and chunk.choices[0].finish_reason:
                    finish_reason = chunk.choices[0].finish_reason
                if text := _text_of(chunk):
                    yield text
        except (OpenAIError, TimeoutError) as error:
            logger.error("llm_stream_failed", model=self._model, **_describe(error))
        finally:
            await stream.close()
        if finish_reason is None:  # after an error, or if the stream just ended
            raise LLMUnavailableError(
                "The AI model stopped in the middle of the answer. Please try again.",
                uncertain_attempts=uncertain_attempts + 1,
            )
        yield StreamFinished(finish_reason, usage)

    async def _open_stream(
        self, messages: Sequence[ChatMessage], max_output_tokens: int
    ) -> tuple[AsyncStream[ChatCompletionChunk], list[ChatCompletionChunk]]:
        """Start a stream and wait for its first text. Returns all chunks up to there."""
        stream = await self._start_stream(messages, max_output_tokens)
        chunks: list[ChatCompletionChunk] = []
        try:
            while (chunk := await anext(stream, None)) is not None:
                chunks.append(chunk)
                if _text_of(chunk):
                    break
        except BaseException:
            await stream.close()
            raise
        return stream, chunks


class OpenAIProvider(ChatCompletionsProvider):
    """Implements LLMProvider with OpenAI's Chat Completions API."""

    name = "openai"

    def __init__(
        self,
        client: AsyncOpenAI,
        model: OpenAIModel,
        *,
        attempt_timeout: float = ATTEMPT_TIMEOUT_SECONDS,
        stream_timeout: float = STREAM_TIMEOUT_SECONDS,
        wait: wait_base = DEFAULT_WAIT,
    ) -> None:
        super().__init__(
            client, model, attempt_timeout=attempt_timeout, stream_timeout=stream_timeout, wait=wait
        )
        self._openai_model: OpenAIModel = model  # the prices and options are per model

    @property
    def price(self) -> Price:
        return PRICES[self._openai_model]

    def highest_image_tokens(self, image: ImageInput) -> int:
        return HIGHEST_IMAGE_TOKENS[self._openai_model](image)

    def expected_image_tokens(self, image: ImageInput) -> int:
        return EXPECTED_IMAGE_TOKENS[self._openai_model](image)

    async def _ask_once(
        self, messages: Sequence[ChatMessage], max_output_tokens: int, tools: Sequence[ToolSpec]
    ) -> ChatCompletion:
        return await self._client.chat.completions.create(
            model=self._openai_model,
            messages=[_to_openai(message) for message in messages],
            max_completion_tokens=max_output_tokens,
            reasoning_effort=_REASONING[self._openai_model],
            # Without tools, both are left out: the request is the same as before Phase 8.
            tools=[_to_tool(tool) for tool in tools] if tools else omit,
            # At most one call per answer. So one step of the agent is one tool, and the
            # limits on steps and cost are easy to check.
            parallel_tool_calls=False if tools else omit,
        )

    async def _start_stream(
        self, messages: Sequence[ChatMessage], max_output_tokens: int
    ) -> AsyncStream[ChatCompletionChunk]:
        return await self._client.chat.completions.create(
            model=self._openai_model,
            messages=[_to_openai(message) for message in messages],
            max_completion_tokens=max_output_tokens,
            reasoning_effort=_REASONING[self._openai_model],
            stream=True,
            stream_options={"include_usage": True},  # otherwise we never learn the cost
        )
