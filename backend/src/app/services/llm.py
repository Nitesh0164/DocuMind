"""The one way to ask a model. Adds the cost guard, tracing and logs to every call."""

import time
from collections.abc import Sequence
from uuid import UUID

from app.core.logging import get_logger
from app.llm.base import (
    DEFAULT_MAX_OUTPUT_TOKENS,
    ChatMessage,
    LLMError,
    LLMProvider,
    LLMResult,
)
from app.llm.pricing import charge_for, highest_usage
from app.llm.prompts import Prompt
from app.llm.tracing import LLMTracer
from app.services.cost_guard import CostGuard

logger = get_logger(__name__)


def _milliseconds_since(started_at: float) -> int:
    return round((time.perf_counter() - started_at) * 1000)  # includes retries


class LLMService:
    def __init__(self, provider: LLMProvider, tracer: LLMTracer, guard: CostGuard) -> None:
        self._provider = provider
        self._tracer = tracer
        self._guard = guard

    async def complete(
        self,
        messages: Sequence[ChatMessage],
        *,
        operation: str,
        user_id: UUID | None,
        prompt: Prompt | None = None,
        max_output_tokens: int = DEFAULT_MAX_OUTPUT_TOKENS,
    ) -> LLMResult:
        """Ask the model, or raise DailyLimitError or LLMError.

        `operation` names the reason in cost reports, such as "chat". `prompt` is the one
        that `messages` were made from. Only its name and version are recorded.
        """
        price = self._provider.price
        highest = charge_for(price, highest_usage(messages, max_output_tokens))  # per attempt
        reservation = await self._guard.reserve(
            self._provider,
            highest.times(self._provider.max_attempts),
            operation=operation,
            user_id=user_id,
        )
        prompt_label = prompt.label if prompt else None
        trace = self._tracer.start(
            self._provider,
            messages,
            operation=operation,
            user_id=user_id,
            prompt_label=prompt_label,
            max_output_tokens=max_output_tokens,
        )
        started_at = time.perf_counter()
        try:
            result = await self._provider.complete(messages, max_output_tokens=max_output_tokens)
        except BaseException as error:  # also when the user leaves and the call is cancelled
            trace.fail(type(error).__name__)
            # After any other error we do not know what was billed: the reservation stays.
            if isinstance(error, LLMError):
                if error.uncertain_attempts == 0:
                    await self._guard.release(reservation)
                else:
                    await self._guard.settle(
                        reservation,
                        highest.times(error.uncertain_attempts),
                        _milliseconds_since(started_at),
                        is_estimate=True,
                    )
            raise
        latency_ms = _milliseconds_since(started_at)
        answered = charge_for(price, result.usage)
        trace.finish(result, answered.cost)

        logger.info(
            "llm_call_finished",
            operation=operation,
            prompt=prompt_label,
            model=self._provider.model,
            input_tokens=result.usage.input_tokens,
            output_tokens=result.usage.output_tokens,
            cost_usd=f"{answered.cost:f}",
            uncertain_attempts=result.uncertain_attempts,
            latency_ms=latency_ms,
            finish_reason=result.finish_reason,
        )
        await self._guard.settle(
            reservation,
            answered.plus(highest.times(result.uncertain_attempts)),
            latency_ms,
            is_estimate=result.uncertain_attempts > 0,
        )
        return result
