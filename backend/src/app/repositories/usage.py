"""Reads and writes usage rows. It never commits: that is the service's decision."""

from decimal import Decimal
from typing import Literal
from uuid import UUID

from sqlalchemy import delete, false, func, select, true, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import UsageLog, User

# Names the lock of count_since() in PostgreSQL. Any number works, if nobody else uses it.
_COUNT_LOCK = 8_100_001
# Names the lock of the limit for all users together.
_TOTAL_COST_LOCK = 8_100_002


class UsageRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def lock_counts(self) -> None:
        """Let all other callers of this method wait until our transaction ends.

        An advisory lock: it locks no row, only a number that the callers agree on. So it
        also protects a limit for all users together, which no single row stands for.
        """
        await self._session.execute(select(func.pg_advisory_xact_lock(_COUNT_LOCK)))

    async def count_since(
        self, operation: str, start_of: Literal["day", "month"], user_id: UUID | None = None
    ) -> int:
        """How many rows this operation has since the day or month began, in UTC.

        Without `user_id`: of everybody, also of users who were deleted since.
        """
        conditions = [
            UsageLog.operation == operation,
            UsageLog.created_at >= func.date_trunc(start_of, func.now(), "UTC"),
        ]
        if user_id is not None:
            conditions.append(UsageLog.user_id == user_id)
        count = await self._session.scalar(
            select(func.count()).select_from(UsageLog).where(*conditions)
        )
        return count or 0

    async def lock_user(self, user_id: UUID) -> None:
        """Let other callers of this method wait until our transaction ends.

        key_share=True makes it FOR NO KEY UPDATE, a weaker lock. Other code can still
        save rows that point to this user, such as documents.
        """
        await self._session.execute(
            select(User.id).where(User.id == user_id).with_for_update(key_share=True)
        )

    async def lock_total_cost(self) -> None:
        """Let all other callers of this method wait until our transaction ends.

        The limit for all users together has no row that could be locked, so the callers
        agree on a number. Always taken after lock_user(), never before: two callers
        that take two locks in the same order cannot wait for each other for ever.
        """
        await self._session.execute(select(func.pg_advisory_xact_lock(_TOTAL_COST_LOCK)))

    async def cost_today_of_all(self, *, with_estimates: bool = True) -> Decimal:
        """Add up all costs since midnight UTC: of every user, of users who were deleted
        since, and of calls without a user."""
        midnight = func.date_trunc("day", func.now(), "UTC")
        total = await self._session.scalar(
            select(func.sum(UsageLog.cost_usd)).where(
                UsageLog.created_at >= midnight,
                true() if with_estimates else UsageLog.is_estimate.is_(False),
            )
        )
        return total or Decimal(0)

    async def cost_today(self, user_id: UUID, *, with_estimates: bool = True) -> Decimal:
        """Add up the user's costs since midnight UTC."""
        midnight = func.date_trunc("day", func.now(), "UTC")
        total = await self._session.scalar(
            select(func.sum(UsageLog.cost_usd)).where(
                UsageLog.user_id == user_id,
                UsageLog.created_at >= midnight,
                true() if with_estimates else UsageLog.is_estimate.is_(False),
            )
        )
        return total or Decimal(0)

    async def cost_of_execution(self, user_id: UUID, execution_id: str) -> tuple[Decimal, bool]:
        """Add up what one chat answer cost. True means that a part of it is an estimate."""
        row = (
            await self._session.execute(
                select(
                    func.coalesce(func.sum(UsageLog.cost_usd), 0),
                    func.coalesce(func.bool_or(UsageLog.is_estimate), false()),
                ).where(UsageLog.user_id == user_id, UsageLog.request_id == execution_id)
            )
        ).one()
        return Decimal(row[0]), row[1]

    async def add(self, usage: UsageLog) -> None:
        self._session.add(usage)
        await self._session.flush()

    async def settle(
        self,
        usage_id: UUID,
        *,
        input_tokens: int,
        output_tokens: int,
        audio_seconds: Decimal | None,
        cost_usd: Decimal,
        latency_ms: int,
        is_estimate: bool,
    ) -> None:
        await self._session.execute(
            update(UsageLog)
            .where(UsageLog.id == usage_id)
            .values(
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                audio_seconds=audio_seconds,
                cost_usd=cost_usd,
                latency_ms=latency_ms,
                is_estimate=is_estimate,
            )
        )

    async def delete(self, usage_id: UUID) -> None:
        await self._session.execute(delete(UsageLog).where(UsageLog.id == usage_id))
