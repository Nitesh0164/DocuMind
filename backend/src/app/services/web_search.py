"""Searches the web for a user, and never more often than our limits allow.

Like the cost guard: a usage row is saved before the search, so that two searches at the
same time cannot both see "below the limit".

1. reserve: lock, count the rows, check both limits, save a row. All in one transaction.
2. search
3. keep the row, or remove it if the service has certainly not searched

If step 3 never happens, the row stays. We rather count too much than too little.
"""

import time
from decimal import Decimal
from typing import Literal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from structlog.contextvars import get_contextvars

from app.core.logging import get_logger
from app.models import UsageLog
from app.repositories.usage import UsageRepository
from app.services.llm import milliseconds_since
from app.websearch.base import WebResult, WebSearch, WebSearchError

logger = get_logger(__name__)

OPERATION = "web_search"  # the name in usage rows


class WebSearchLimitError(Exception):
    """No search is left: for this user today, or for everybody this month."""

    def __init__(self, limit: Literal["user_day", "month"]) -> None:
        super().__init__()
        self.limit = limit


class WebSearchService:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        client: WebSearch,
        *,
        per_user_per_day: int,
        per_month: int,
    ) -> None:
        self._session_factory = session_factory
        self._client = client
        self._per_user_per_day = per_user_per_day
        self._per_month = per_month

    async def search(self, user_id: UUID, query: str) -> list[WebResult]:
        """Raises WebSearchLimitError or WebSearchError.

        The caller decides what may be in `query`. It leaves our server, so it must hold
        nothing from the user's documents.
        """
        usage_id = await self._reserve(user_id)
        started_at = time.perf_counter()
        try:
            results = await self._client.search(query)
        except WebSearchError as error:
            if error.counted:
                await self._keep(usage_id, milliseconds_since(started_at))
            else:
                await self._release(usage_id)
            raise
        # After any other error, or if the caller gave up, the row stays as it is.
        await self._keep(usage_id, milliseconds_since(started_at))
        return results

    async def _reserve(self, user_id: UUID) -> UUID:
        context = get_contextvars()
        usage = UsageLog(
            user_id=user_id,
            operation=OPERATION,
            provider=self._client.name,
            model=self._client.model,
            input_tokens=0,
            output_tokens=0,
            cost_usd=Decimal(0),  # the free plan. The limits below keep us inside it
            is_estimate=True,  # until we know that the search has ended
            latency_ms=0,
            request_id=context.get("execution_id") or context.get("request_id"),
        )
        # Committed before the search, so the lock lasts only milliseconds.
        async with self._session_factory() as session:
            repository = UsageRepository(session)
            await repository.lock_counts()
            if await repository.count_since(OPERATION, "month") >= self._per_month:
                logger.warning("web_search_limit_reached", limit="month")
                raise WebSearchLimitError("month")
            today = await repository.count_since(OPERATION, "day", user_id)
            if today >= self._per_user_per_day:
                logger.warning("web_search_limit_reached", limit="user_day", user_id=str(user_id))
                raise WebSearchLimitError("user_day")
            await repository.add(usage)
            await session.commit()
        return usage.id

    async def _keep(self, usage_id: UUID, latency_ms: int) -> None:
        """Never raises: the search is done, and its results are worth more than this row."""
        try:
            async with self._session_factory() as session:
                await UsageRepository(session).settle(
                    usage_id,
                    input_tokens=0,
                    output_tokens=0,
                    audio_seconds=None,
                    cost_usd=Decimal(0),
                    latency_ms=latency_ms,
                    is_estimate=False,
                )
                await session.commit()
        except Exception:
            logger.exception("usage_not_settled", usage_id=str(usage_id))

    async def _release(self, usage_id: UUID) -> None:
        """Never raises, so the caller can report the original error."""
        try:
            async with self._session_factory() as session:
                await UsageRepository(session).delete(usage_id)
                await session.commit()
        except Exception:
            logger.exception("usage_not_released", usage_id=str(usage_id))
