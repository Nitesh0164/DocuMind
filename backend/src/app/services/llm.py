"""The one way to ask a model. Adds the cost guard, tracing and logs to every call."""

import time
from collections.abc import AsyncGenerator, Sequence
from contextlib import aclosing
from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from app.core.logging import get_logger
from app.llm.base import (
    DEFAULT_MAX_OUTPUT_TOKENS,
    ChatMessage,
    LLMError,
    LLMProvider,
    LLMResult,
    StreamFinished,
    StreamStarted,
    TokenUsage,
    ToolSpec,
)
from app.llm.openai_provider import allowed_attempts
from app.llm.pricing import CallCost, Charge, charge_for, expected_usage, highest_usage
from app.llm.prompts import Prompt
from app.llm.tracing import LLMTracer
from app.services.cost_guard import CostGuard

logger = get_logger(__name__)


def milliseconds_since(started_at: float) -> int:
    return round((time.perf_counter() - started_at) * 1000)  # includes retries


@dataclass
class StreamOutcome:
    """How a stream has ended. stream() fills it in, for a caller that wants to know."""

    # "stop": the model said all that it wanted to say. "length": it was cut off.
    # None: the stream has not ended, or it ended without saying why.
    finish_reason: str | None = None

    @property
    def is_complete(self) -> bool:
        return self.finish_reason == "stop"


class LLMService:
    def __init__(self, provider: LLMProvider, tracer: LLMTracer, guard: CostGuard) -> None:
        self._provider = provider
        self._tracer = tracer
        self._guard = guard

    @property
    def model(self) -> str:
        return self._provider.model

    def _highest_charge(
        self,
        messages: Sequence[ChatMessage],
        max_output_tokens: int,
        tools: Sequence[ToolSpec] = (),
    ) -> Charge:
        usage = highest_usage(
            messages, max_output_tokens, self._provider.highest_image_tokens, tools=tools
        )
        return charge_for(self._provider.price, usage)

    def estimate(
        self,
        messages: Sequence[ChatMessage],
        max_output_tokens: int,
        tools: Sequence[ToolSpec] = (),
        max_attempts: int | None = None,
    ) -> CallCost:
        """What complete() with the same arguments will reserve, and about what it costs.

        For work that needs several calls, see calculate_budget(). The agent also uses
        `reserved` to stop before a call that could go over its own limit.
        """
        usage = expected_usage(
            messages, max_output_tokens, self._provider.expected_image_tokens, tools=tools
        )
        highest = self._highest_charge(messages, max_output_tokens, tools)
        attempts = allowed_attempts(self._provider.max_attempts, max_attempts)
        return CallCost(
            expected=charge_for(self._provider.price, usage).cost,
            reserved=highest.times(attempts).cost,
        )

    def highest_cost(
        self, input_tokens: int, max_output_tokens: int, max_attempts: int | None = None
    ) -> Decimal:
        """What complete() reserves at most for messages that count as this many tokens.

        The same sum as in estimate(). The agent uses it before the messages exist: for
        the money that it keeps for its answer.
        """
        usage = TokenUsage(input_tokens, max_output_tokens, cache_write_tokens=input_tokens)
        attempts = allowed_attempts(self._provider.max_attempts, max_attempts)
        return charge_for(self._provider.price, usage).times(attempts).cost

    async def check_cost(self, user_id: UUID, cost: Decimal) -> None:
        """Raise TooExpensiveError if work that costs this much does not fit into today.

        It reserves nothing. See CostGuard.check_total().
        """
        await self._guard.check_total(user_id, cost)

    async def check_budget(
        self,
        user_id: UUID,
        messages: Sequence[ChatMessage],
        *,
        max_output_tokens: int = DEFAULT_MAX_OUTPUT_TOKENS,
    ) -> None:
        """Raise TooExpensiveError if complete() could not reserve enough money today."""
        highest = self._highest_charge(messages, max_output_tokens)
        await self._guard.check_total(user_id, highest.times(self._provider.max_attempts).cost)

    async def complete(
        self,
        messages: Sequence[ChatMessage],
        *,
        operation: str,
        user_id: UUID | None,
        prompt: Prompt | None = None,
        max_output_tokens: int = DEFAULT_MAX_OUTPUT_TOKENS,
        tools: Sequence[ToolSpec] = (),
        max_attempts: int | None = None,
    ) -> LLMResult:
        """Ask the model, or raise DailyLimitError or LLMError.

        `operation` names the reason in cost reports, such as "chat". `prompt` is the one
        that `messages` were made from. Only its name and version are recorded. With
        `tools`, the model may ask for one of them instead of answering. Nothing here runs
        a tool: the caller decides that. `max_attempts` lowers the number of attempts, and
        with it the money that is reserved.
        """
        price = self._provider.price
        highest = self._highest_charge(messages, max_output_tokens, tools)  # per attempt
        attempts = allowed_attempts(self._provider.max_attempts, max_attempts)
        reservation = await self._guard.reserve(
            self._provider,
            highest.times(attempts),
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
            result = await self._provider.complete(
                messages, max_output_tokens=max_output_tokens, tools=tools, max_attempts=attempts
            )
        except BaseException as error:  # also when the user leaves and the call is cancelled
            trace.fail(type(error).__name__)
            await self._guard.settle_failed(
                reservation, error, highest, milliseconds_since(started_at)
            )
            raise
        latency_ms = milliseconds_since(started_at)
        answered = charge_for(price, result.usage)
        trace.finish(result, answered.cost)
        if answered.input_tokens > highest.input_tokens:
            # Our rules for images are wrong. Correct them in app/llm/pricing.py.
            logger.error(
                "llm_tokens_underestimated",
                model=self._provider.model,
                expected=highest.input_tokens,
                billed=answered.input_tokens,
            )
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
            tools_asked=[call.name for call in result.tool_calls],  # names only, no arguments
        )
        await self._guard.settle(
            reservation,
            answered.plus(highest.times(result.uncertain_attempts)),
            latency_ms,
            is_estimate=result.uncertain_attempts > 0,
        )
        return result

    async def stream(
        self,
        messages: Sequence[ChatMessage],
        *,
        operation: str,
        user_id: UUID,
        prompt: Prompt,
        max_output_tokens: int = DEFAULT_MAX_OUTPUT_TOKENS,
        outcome: StreamOutcome | None = None,
    ) -> AsyncGenerator[str]:
        """Like complete(), but yields the answer piece by piece. Use it with aclosing().

        If the caller stops early, we never learn the real cost. Then the highest cost of
        each attempt that was made is charged. `outcome` is filled in when the stream ends.
        """
        price = self._provider.price
        highest = self._highest_charge(messages, max_output_tokens)  # per attempt
        reservation = await self._guard.reserve(
            self._provider,
            highest.times(self._provider.max_attempts),
            operation=operation,
            user_id=user_id,
        )
        trace = self._tracer.start(
            self._provider,
            messages,
            operation=operation,
            user_id=user_id,
            prompt_label=prompt.label,
            max_output_tokens=max_output_tokens,
        )
        started_at = time.perf_counter()
        started: StreamStarted | None = None
        finished: StreamFinished | None = None
        pieces: list[str] = []
        try:
            events = self._provider.stream(messages, max_output_tokens=max_output_tokens)
            async with aclosing(events):
                async for event in events:
                    match event:
                        case StreamStarted():
                            started = event
                        case StreamFinished():
                            finished = event
                        case str():
                            pieces.append(event)
                            yield event
        except BaseException as error:  # also when the user leaves
            trace.fail(type(error).__name__)
            latency_ms = milliseconds_since(started_at)
            if isinstance(error, LLMError) or started is None:
                # Before the start, we cannot tell how many attempts were made. Then the
                # whole reservation stays.
                await self._guard.settle_failed(reservation, error, highest, latency_ms)
            else:
                await self._guard.settle(
                    reservation,
                    highest.times(started.uncertain_attempts + 1),
                    latency_ms,
                    is_estimate=True,
                )
            raise
        latency_ms = milliseconds_since(started_at)
        if outcome is not None and finished is not None:
            outcome.finish_reason = finished.finish_reason
        uncertain_attempts = started.uncertain_attempts if started else 0
        if finished is None or finished.usage is None:
            logger.error("llm_usage_missing", model=self._provider.model)
            trace.fail("usage missing")
            charge = highest.times(uncertain_attempts + 1)
            is_estimate = True
        else:
            answered = charge_for(price, finished.usage)
            result = LLMResult("".join(pieces), finished.usage, finished.finish_reason)
            trace.finish(result, answered.cost)
            charge = answered.plus(highest.times(uncertain_attempts))
            is_estimate = uncertain_attempts > 0
        logger.info(
            "llm_stream_finished",
            operation=operation,
            prompt=prompt.label,
            model=self._provider.model,
            input_tokens=charge.input_tokens,
            output_tokens=charge.output_tokens,
            cost_usd=f"{charge.cost:f}",
            uncertain_attempts=uncertain_attempts,
            latency_ms=latency_ms,
            finish_reason=finished.finish_reason if finished else None,
        )
        await self._guard.settle(reservation, charge, latency_ms, is_estimate=is_estimate)
