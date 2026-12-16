"""Asks OpenAI's chat models. It knows nothing about users, costs or the database."""

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from http import HTTPStatus
from typing import TypeVar

from openai import (
    APIConnectionError,
    APIStatusError,
    AsyncOpenAI,
    Omit,
    OpenAIError,
    RateLimitError,
    omit,
)
from openai.types.chat import ChatCompletion, ChatCompletionMessageParam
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
    LLMError,
    LLMResult,
    LLMUnavailableError,
    Price,
    TokenUsage,
)
from app.llm.pricing import PRICES

MAX_ATTEMPTS = 3
ATTEMPT_TIMEOUT_SECONDS = 30.0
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


async def ask_with_retries(
    ask_once: Callable[[], Awaitable[T]], *, model: str, attempt_timeout: float, wait: wait_base
) -> tuple[T, int]:
    """Return the answer, and how many attempts failed but may still be billed.

    Raises LLMError with that number if no attempt worked. This is the only place that
    repeats a paid request, so the cost guard can rely on MAX_ATTEMPTS.
    """
    retrying = AsyncRetrying(
        retry=retry_if_exception(is_retryable),
        stop=stop_after_attempt(MAX_ATTEMPTS),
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


def _to_openai(message: ChatMessage) -> ChatCompletionMessageParam:
    # Written out per role, because the SDK has a separate type for each.
    match message.role:
        case "system":
            return {"role": "system", "content": message.content}
        case "user":
            return {"role": "user", "content": message.content}
        case "assistant":
            return {"role": "assistant", "content": message.content}


def _to_result(completion: ChatCompletion, uncertain_attempts: int) -> LLMResult:
    if not completion.choices or completion.usage is None:
        logger.error("llm_answer_incomplete", completion_id=completion.id)
        raise LLMError(
            "The AI model could not answer. Please try again later.",
            uncertain_attempts=uncertain_attempts + 1,  # this one was certainly processed
        )
    choice, usage = completion.choices[0], completion.usage
    details = usage.prompt_tokens_details
    return LLMResult(
        # A refusal comes in its own field. Text can also be missing if the limit was hit.
        text=choice.message.content or choice.message.refusal or "",
        usage=TokenUsage(
            input_tokens=usage.prompt_tokens,
            output_tokens=usage.completion_tokens,
            cached_tokens=(details.cached_tokens or 0) if details else 0,
            cache_write_tokens=(details.cache_write_tokens or 0) if details else 0,
        ),
        finish_reason=choice.finish_reason,
        uncertain_attempts=uncertain_attempts,
    )


class OpenAIProvider:
    """Implements LLMProvider with OpenAI's Chat Completions API."""

    name = "openai"

    def __init__(
        self,
        client: AsyncOpenAI,
        model: OpenAIModel,
        *,
        attempt_timeout: float = ATTEMPT_TIMEOUT_SECONDS,
        wait: wait_base = DEFAULT_WAIT,
    ) -> None:
        self._client = client
        self._model: OpenAIModel = model
        self._attempt_timeout = attempt_timeout
        self._wait = wait

    @property
    def model(self) -> str:
        return self._model

    @property
    def price(self) -> Price:
        return PRICES[self._model]

    @property
    def max_attempts(self) -> int:
        return MAX_ATTEMPTS

    async def complete(
        self, messages: Sequence[ChatMessage], *, max_output_tokens: int
    ) -> LLMResult:
        completion, uncertain_attempts = await ask_with_retries(
            lambda: self._ask_once(messages, max_output_tokens),
            model=self._model,
            attempt_timeout=self._attempt_timeout,
            wait=self._wait,
        )
        return _to_result(completion, uncertain_attempts)

    async def _ask_once(
        self, messages: Sequence[ChatMessage], max_output_tokens: int
    ) -> ChatCompletion:
        return await self._client.chat.completions.create(
            model=self._model,
            messages=[_to_openai(message) for message in messages],
            max_completion_tokens=max_output_tokens,
            reasoning_effort=_REASONING[self._model],
        )
