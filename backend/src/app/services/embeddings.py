"""The one way to buy embeddings. Adds the cost guard, tracing and logs to every batch."""

import time
from collections.abc import Sequence
from decimal import Decimal
from uuid import UUID

from app.core.logging import get_logger
from app.llm.base import EmbeddingProvider, TokenUsage
from app.llm.pricing import Charge, charge_for
from app.llm.tracing import LLMTracer
from app.services.cost_guard import CostGuard
from app.services.llm import milliseconds_since

logger = get_logger(__name__)

OPERATION = "embedding"  # the name of document chunks in cost reports


class EmbeddingService:
    def __init__(self, provider: EmbeddingProvider, tracer: LLMTracer, guard: CostGuard) -> None:
        self._provider = provider
        self._tracer = tracer
        self._guard = guard

    @property
    def model(self) -> str:
        return self._provider.model

    async def check_budget(self, user_id: UUID, tokens: int) -> None:
        """Raise TooExpensiveError if this many tokens cannot fit into today's budget."""
        await self._guard.check_total(user_id, self._charge(tokens).cost)

    async def embed(
        self, texts: Sequence[Sequence[int]], *, user_id: UUID, operation: str = OPERATION
    ) -> list[list[float]]:
        """Return one vector per text, or raise DailyLimitError or LLMError.

        Each text is a list of token numbers. Their count is exactly what OpenAI bills, for
        each attempt.
        """
        highest = self._charge(sum(len(tokens) for tokens in texts))  # per attempt
        reservation = await self._guard.reserve(
            self._provider,
            highest.times(self._provider.max_attempts),
            operation=operation,
            user_id=user_id,
        )
        trace = self._tracer.start_embedding(
            self._provider, texts=len(texts), operation=operation, user_id=user_id
        )
        started_at = time.perf_counter()
        try:
            result = await self._provider.embed(texts)
        except BaseException as error:  # also when the job is cancelled
            trace.fail(type(error).__name__)
            await self._guard.settle_failed(
                reservation, error, highest, milliseconds_since(started_at)
            )
            raise
        latency_ms = milliseconds_since(started_at)
        billed = charge_for(self._provider.price, result.usage)
        trace.finish_embedding(result, billed.cost)
        if billed.input_tokens > highest.input_tokens:
            logger.error(
                "embedding_tokens_underestimated",
                expected=highest.input_tokens,
                billed=billed.input_tokens,
            )
        logger.info(
            "embeddings_created",
            model=self._provider.model,
            texts=len(texts),
            input_tokens=billed.input_tokens,
            cost_usd=f"{billed.cost:f}",
            uncertain_attempts=result.uncertain_attempts,
            latency_ms=latency_ms,
        )
        await self._guard.settle(
            reservation,
            billed.plus(highest.times(result.uncertain_attempts)),
            latency_ms,
            is_estimate=result.uncertain_attempts > 0,
        )
        return result.vectors

    def highest_cost(self, tokens: int) -> Decimal:
        """What embed() reserves for texts with this many tokens in all."""
        return self._charge(tokens).times(self._provider.max_attempts).cost

    def _charge(self, tokens: int) -> Charge:
        return charge_for(self._provider.price, TokenUsage(tokens, 0))
