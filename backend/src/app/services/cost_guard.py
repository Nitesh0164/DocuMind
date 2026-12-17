"""Keeps each user below their daily limit, and records what every call costs.

We learn the real cost only after a call. Two calls at the same time could both see
"below the limit" and both spend. So the highest possible cost is reserved first:

1. reserve: check the limit and save a usage row with the highest cost of all attempts
2. the caller asks the model, which can take several attempts
3. settle: save the real cost, plus the highest cost of each attempt that failed but may
   still be billed, or
   release: remove the row, because the call certainly cost nothing

If step 3 never happens, the reservation stays. We rather count too much than too little.
"""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from http import HTTPStatus
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from structlog.contextvars import get_contextvars

from app.core.exceptions import AppError
from app.core.logging import get_logger
from app.llm.base import LLMError, NamedModel
from app.llm.pricing import Charge
from app.models import UsageLog
from app.repositories.usage import UsageRepository

logger = get_logger(__name__)


def seconds_until_tomorrow(now: datetime) -> int:
    """Until the next midnight in UTC, when the daily limit starts again."""
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
    return int((midnight - now).total_seconds()) + 1


class DailyLimitError(AppError):
    status_code = HTTPStatus.TOO_MANY_REQUESTS
    code = "daily_limit_reached"

    def __init__(self) -> None:
        super().__init__("You have reached your daily limit. It starts again at 00:00 UTC.")
        self.headers = {"Retry-After": str(seconds_until_tomorrow(datetime.now(UTC)))}


class TooExpensiveError(Exception):
    """The work costs more than the user may still spend. Nothing was reserved or spent."""

    def __init__(self, *, possible_tomorrow: bool) -> None:
        super().__init__()
        self.possible_tomorrow = possible_tomorrow


class CostGuard:
    def __init__(
        self, session_factory: async_sessionmaker[AsyncSession], daily_limit: Decimal
    ) -> None:
        self._session_factory = session_factory
        self._daily_limit = daily_limit

    async def reserve(
        self, provider: NamedModel, highest: Charge, *, operation: str, user_id: UUID | None
    ) -> UUID:
        """Save the highest possible cost, or raise DailyLimitError.

        Any other error also stops the call: what we cannot record, we do not buy.
        Calls without a user, such as evals, are recorded but not limited.
        """
        context = get_contextvars()
        usage = UsageLog(
            user_id=user_id,
            operation=operation,
            provider=provider.name,
            model=provider.model,
            input_tokens=highest.input_tokens,
            output_tokens=highest.output_tokens,
            audio_seconds=highest.audio_seconds or None,
            cost_usd=highest.cost,
            is_estimate=True,
            latency_ms=0,
            # Callers may choose the request_id, so two requests can have the same one. The
            # execution_id of a chat answer is always ours, and unique.
            request_id=context.get("execution_id") or context.get("request_id"),
        )
        # Committed before the model is asked, so the lock lasts only milliseconds.
        async with self._session_factory() as session:
            repository = UsageRepository(session)
            if user_id is not None:
                await repository.lock_user(user_id)
                spent = await repository.cost_today(user_id)
                if spent + highest.cost > self._daily_limit:
                    logger.warning(
                        "daily_limit_reached",
                        user_id=str(user_id),
                        spent_usd=f"{spent:f}",
                        needed_usd=f"{highest.cost:f}",
                    )
                    raise DailyLimitError
            await repository.add(usage)
            await session.commit()
        return usage.id

    async def check_total(self, user_id: UUID, cost: Decimal) -> None:
        """Raise TooExpensiveError if work with several calls cannot fit into today's budget.

        This only avoids starting in vain. It reserves nothing, so each call must still use
        reserve(). Amounts that are reserved by other calls are ignored here, because most
        of that money comes back within seconds.
        """
        if cost > self._daily_limit:
            raise TooExpensiveError(possible_tomorrow=False)
        async with self._session_factory() as session:
            spent = await UsageRepository(session).cost_today(user_id, with_estimates=False)
        if spent + cost > self._daily_limit:
            raise TooExpensiveError(possible_tomorrow=True)

    async def settle_failed(
        self, reservation: UUID, error: BaseException, highest: Charge, latency_ms: int
    ) -> None:
        """Keep the highest cost of every attempt that may be billed, although all failed.

        `highest` is for one attempt. After an unknown error or a cancellation we do not
        know what was billed, so the whole reservation stays.
        """
        if isinstance(error, LLMError):
            if error.uncertain_attempts == 0:
                await self.release(reservation)
            else:
                await self.settle(
                    reservation,
                    highest.times(error.uncertain_attempts),
                    latency_ms,
                    is_estimate=True,
                )

    async def settle(
        self, reservation: UUID, charge: Charge, latency_ms: int, *, is_estimate: bool
    ) -> None:
        """Replace the reserved numbers. Never raises: the user has paid for the answer."""
        try:
            async with self._session_factory() as session:
                await UsageRepository(session).settle(
                    reservation,
                    input_tokens=charge.input_tokens,
                    output_tokens=charge.output_tokens,
                    audio_seconds=charge.audio_seconds or None,
                    cost_usd=charge.cost,
                    latency_ms=latency_ms,
                    is_estimate=is_estimate,
                )
                await session.commit()
        except Exception:
            logger.exception("usage_not_settled", usage_id=str(reservation))

    async def release(self, reservation: UUID) -> None:
        """Remove the row. Never raises, so the caller can report the original error."""
        try:
            async with self._session_factory() as session:
                await UsageRepository(session).delete(reservation)
                await session.commit()
        except Exception:
            logger.exception("usage_not_released", usage_id=str(reservation))
