"""The one way to ask a model. Adds tracing, cost and a usage row to every call."""

import time
from collections.abc import Sequence
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from structlog.contextvars import get_contextvars

from app.core.logging import get_logger
from app.llm.base import DEFAULT_MAX_OUTPUT_TOKENS, ChatMessage, LLMProvider, LLMResult
from app.llm.pricing import calculate_cost
from app.llm.tracing import LLMTracer
from app.models import UsageLog
from app.repositories.usage import UsageRepository

logger = get_logger(__name__)


class LLMService:
    def __init__(
        self,
        provider: LLMProvider,
        tracer: LLMTracer,
        session_factory: async_sessionmaker[AsyncSession],
    ) -> None:
        self._provider = provider
        self._tracer = tracer
        self._session_factory = session_factory

    async def complete(
        self,
        messages: Sequence[ChatMessage],
        *,
        operation: str,
        user_id: UUID | None,
        max_output_tokens: int = DEFAULT_MAX_OUTPUT_TOKENS,
    ) -> LLMResult:
        """Ask the model. `operation` names the reason in cost reports, such as "chat"."""
        trace = self._tracer.start(
            self._provider,
            messages,
            operation=operation,
            user_id=user_id,
            max_output_tokens=max_output_tokens,
        )
        started_at = time.perf_counter()
        try:
            result = await self._provider.complete(messages, max_output_tokens=max_output_tokens)
        except BaseException as error:  # also when the user leaves and the call is cancelled
            trace.fail(type(error).__name__)
            raise
        latency_ms = round((time.perf_counter() - started_at) * 1000)  # includes retries
        cost = calculate_cost(self._provider.price, result.usage)
        trace.finish(result, cost)

        logger.info(
            "llm_call_finished",
            operation=operation,
            model=self._provider.model,
            input_tokens=result.usage.input_tokens,
            output_tokens=result.usage.output_tokens,
            cost_usd=f"{cost:f}",
            latency_ms=latency_ms,
            finish_reason=result.finish_reason,
        )
        await self._save_usage(
            UsageLog(
                user_id=user_id,
                operation=operation,
                provider=self._provider.name,
                model=self._provider.model,
                input_tokens=result.usage.input_tokens,
                output_tokens=result.usage.output_tokens,
                cost_usd=cost,
                latency_ms=latency_ms,
                request_id=get_contextvars().get("request_id"),
            )
        )
        return result

    async def _save_usage(self, usage: UsageLog) -> None:
        """Save in a transaction of its own.

        The money is spent, so the row must stay even if the request fails later. If
        saving fails, the user still gets the answer that was paid for.
        """
        try:
            async with self._session_factory() as session:
                await UsageRepository(session).add(usage)
                await session.commit()
        except Exception:
            logger.exception("usage_not_saved")
