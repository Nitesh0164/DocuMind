"""Keeps each user below their daily limit, and all users together below the limit of
the server if it has one. Records what every call costs.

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
    text = "You have reached your daily limit. It starts again at 00:00 UTC."

    def __init__(self) -> None:
        super().__init__(self.text)
        self.headers = {"Retry-After": str(seconds_until_tomorrow(datetime.now(UTC)))}


class TotalLimitError(DailyLimitError):
    """All users together have spent what the server may spend today. A kind of
    DailyLimitError, so everything that waits for tomorrow after that one also waits
    after this one: a document stays in the queue, and a chat gets the same 429."""

    code = "service_limit_reached"
    text = "This server has reached its limit for today. It starts again at 00:00 UTC."


class TooExpensiveError(Exception):
    """The work costs more than the user may still spend. Nothing was reserved or spent."""

    def __init__(self, *, possible_tomorrow: bool) -> None:
        super().__init__()
        self.possible_tomorrow = possible_tomorrow


class CostGuard:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        daily_limit: Decimal,
        total_limit: Decimal | None = None,
    ) -> None:
        """`daily_limit` is for one user, `total_limit` for all together. None: no such limit."""
        self._session_factory = session_factory
        self._daily_limit = daily_limit
        self._total_limit = total_limit

    async def reserve(
        self, provider: NamedModel, highest: Charge, *, operation: str, user_id: UUID | None
    ) -> UUID:
        """Save the highest possible cost, or raise DailyLimitError or TotalLimitError.

        Any other error also stops the call: what we cannot record, we do not buy.
        Calls without a user, such as evals, are recorded and have no limit of their own.
        The limit for all together counts them too, and stops them too.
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
            if self._total_limit is not None:
                # Every call that costs money comes through here, whoever makes it: a
                # question, an upload in the worker, a second tab. They wait for each
                # other at this lock. So two calls can never both see "there is room"
                # and both spend. A reservation counts as spent until it is settled.
                await repository.lock_total_cost()
                spent_by_all = await repository.cost_today_of_all()
                if spent_by_all + highest.cost > self._total_limit:
                    logger.warning(
                        "total_limit_reached",
                        user_id=None if user_id is None else str(user_id),
                        spent_usd=f"{spent_by_all:f}",
                        needed_usd=f"{highest.cost:f}",
                    )
                    raise TotalLimitError
            await repository.add(usage)
            await session.commit()
        return usage.id

    async def check_total(self, user_id: UUID, cost: Decimal) -> None:
        """Raise TooExpensiveError if work with several calls cannot fit into today's budget.

        This only avoids starting in vain. It reserves nothing, so each call must still use
        reserve(). Amounts that are reserved by other calls are ignored here, because most
        of that money comes back within seconds.
        """
        smallest_limit = min(self._daily_limit, self._total_limit or self._daily_limit)
        if cost > smallest_limit:
            raise TooExpensiveError(possible_tomorrow=False)
        async with self._session_factory() as session:
            repository = UsageRepository(session)
            spent = await repository.cost_today(user_id, with_estimates=False)
            spent_by_all = (
                None
                if self._total_limit is None
                else await repository.cost_today_of_all(with_estimates=False)
            )
        if spent + cost > self._daily_limit:
            raise TooExpensiveError(possible_tomorrow=True)
        if (
            self._total_limit is not None
            and spent_by_all is not None
            and spent_by_all + cost > self._total_limit
        ):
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
