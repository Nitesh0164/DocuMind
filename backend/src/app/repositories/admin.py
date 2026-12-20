"""Reads numbers about all users, for the admin page. It writes nothing.

This is the only place that reads across users on purpose. So it selects single columns,
and never a whole row: a password hash, a file name, a storage key or the text of a chat
cannot leave the database through it.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, ScalarSelect, func, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

from app.models import (
    ContentType,
    DeletionStatus,
    Document,
    DocumentDeletion,
    DocumentStatus,
    UsageLog,
    User,
    UserRole,
)
from app.models.usage import CACHE_PROVIDER

After = tuple[datetime, UUID]  # created_at and ID of the last row of the page before


@dataclass(frozen=True)
class Costs:
    """What a set of usage rows adds up to.

    A row is an estimate while its call runs, and stays one if OpenAI never said what the
    call used. Its cost is then the highest that the call can have cost. So the two sums
    are kept apart: `recorded_usd` is known, `estimated_usd` is an upper limit.
    """

    recorded_usd: Decimal
    estimated_usd: Decimal
    model_calls: int  # calls of a model, paid or free. Without answers from the cache
    estimated_calls: int  # those of them whose cost is an estimate
    cache_hits: int  # answers that came from the cache and cost nothing


@dataclass(frozen=True)
class DocumentGroup:
    documents: int
    size_bytes: int


@dataclass(frozen=True)
class UserRow:
    id: UUID
    email: str
    full_name: str | None
    role: UserRole
    is_active: bool
    created_at: datetime
    documents: int
    storage_bytes: int
    recorded_usd: Decimal
    estimated_usd: Decimal


@dataclass(frozen=True)
class DocumentRow:
    id: UUID
    owner_id: UUID
    owner_email: str
    type: ContentType
    size_bytes: int
    status: DocumentStatus
    created_at: datetime


@dataclass(frozen=True)
class CleanupRow:
    """A deleted document whose vectors and files are not surely gone yet. IDs, numbers
    and a short code: not its storage key, and nothing that a user wrote."""

    document_id: UUID
    owner_id: UUID
    status: DeletionStatus
    attempts: int
    last_error: str | None
    created_at: datetime
    updated_at: datetime
    next_attempt_at: datetime


_IS_CACHE_HIT = UsageLog.provider == CACHE_PROVIDER
_IS_ESTIMATE = UsageLog.is_estimate.is_(True)
# A cache hit costs 0 and is never an estimate, so it changes neither of the two sums.
_COSTS = (
    func.coalesce(func.sum(UsageLog.cost_usd).filter(~_IS_ESTIMATE), 0),
    func.coalesce(func.sum(UsageLog.cost_usd).filter(_IS_ESTIMATE), 0),
    func.count().filter(~_IS_CACHE_HIT),
    func.count().filter(_IS_ESTIMATE),
    func.count().filter(_IS_CACHE_HIT),
)
_DAY = func.date_trunc("day", UsageLog.created_at, "UTC")
_TODAY = func.date_trunc("day", func.now(), "UTC")


def _costs(row: Sequence[object]) -> Costs:
    recorded, estimated, calls, estimated_calls, cached = row
    return Costs(
        Decimal(str(recorded)),
        Decimal(str(estimated)),
        int(str(calls)),
        int(str(estimated_calls)),
        int(str(cached)),
    )


def _sum_of(
    column: InstrumentedAttribute[Any], *conditions: ColumnElement[bool]
) -> ScalarSelect[Any]:
    """The sum of a column over the rows that fit, or 0. To be used inside another query."""
    return select(func.coalesce(func.sum(column), 0)).where(*conditions).scalar_subquery()


class AdminRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def count_users(self) -> int:
        return await self._session.scalar(select(func.count()).select_from(User)) or 0

    async def count_documents(self) -> int:
        return await self._session.scalar(select(func.count()).select_from(Document)) or 0

    async def cleanups_by_status(self) -> dict[DeletionStatus, int]:
        rows = await self._session.execute(
            select(DocumentDeletion.status, func.count()).group_by(DocumentDeletion.status)
        )
        return {status: count for status, count in rows}

    async def list_open_cleanups(self, limit: int) -> list[CleanupRow]:
        """Those that are not verified yet: the failed ones first, then the oldest."""
        rows = await self._session.execute(
            select(
                DocumentDeletion.document_id,
                DocumentDeletion.owner_id,
                DocumentDeletion.status,
                DocumentDeletion.attempts,
                DocumentDeletion.last_error,
                DocumentDeletion.created_at,
                DocumentDeletion.updated_at,
                DocumentDeletion.next_attempt_at,
            )
            .where(DocumentDeletion.status != DeletionStatus.VERIFIED)
            .order_by(
                (DocumentDeletion.status != DeletionStatus.FAILED),  # false sorts first
                DocumentDeletion.created_at,
                DocumentDeletion.id,
            )
            .limit(limit)
        )
        return [CleanupRow(*row) for row in rows]

    async def documents_by_status(self) -> dict[DocumentStatus, DocumentGroup]:
        rows = await self._session.execute(
            select(
                Document.status, func.count(), func.coalesce(func.sum(Document.size_bytes), 0)
            ).group_by(Document.status)
        )
        return {status: DocumentGroup(count, int(size)) for status, count, size in rows}

    async def documents_by_type(self) -> dict[ContentType, DocumentGroup]:
        rows = await self._session.execute(
            select(
                Document.type, func.count(), func.coalesce(func.sum(Document.size_bytes), 0)
            ).group_by(Document.type)
        )
        return {kind: DocumentGroup(count, int(size)) for kind, count, size in rows}

    async def costs(self) -> Costs:
        """Of all time and of everybody, also of users who were deleted since."""
        return _costs((await self._session.execute(select(*_COSTS))).one())

    async def daily_costs(self, days: int) -> tuple[date, dict[date, Costs]]:
        """Today in UTC, and the costs of each of the last `days` days that has any.

        Days are days in UTC, like the daily budget of a user.
        """
        today_at = await self._session.scalar(select(_TODAY))
        if today_at is None:
            raise RuntimeError("The database did not say what day it is")
        rows = await self._session.execute(
            select(_DAY, *_COSTS)
            .where(UsageLog.created_at >= _TODAY - timedelta(days=days - 1))
            .group_by(_DAY)
        )
        return today_at.date(), {row[0].date(): _costs(row[1:]) for row in rows}

    async def list_users(self, limit: int, *, after: After | None) -> list[UserRow]:
        """The newest accounts first, each with what it holds and what it has cost."""
        mine = Document.owner_id == User.id
        spent = UsageLog.user_id == User.id
        query = select(
            User.id,
            User.email,
            User.full_name,
            User.role,
            User.is_active,
            User.created_at,
            # Each of these is worked out only for the users of this page.
            select(func.count()).select_from(Document).where(mine).scalar_subquery(),
            _sum_of(Document.size_bytes, mine),
            _sum_of(UsageLog.cost_usd, spent, ~_IS_ESTIMATE),
            _sum_of(UsageLog.cost_usd, spent, _IS_ESTIMATE),
        )
        if after is not None:
            query = query.where(tuple_(User.created_at, User.id) < after)
        rows = await self._session.execute(
            query.order_by(User.created_at.desc(), User.id.desc()).limit(limit)
        )
        return [
            UserRow(
                row[0],
                row[1],
                row[2],
                row[3],
                row[4],
                row[5],
                int(row[6]),
                int(row[7]),
                Decimal(str(row[8])),
                Decimal(str(row[9])),
            )
            for row in rows
        ]

    async def list_documents(self, limit: int, *, after: After | None) -> list[DocumentRow]:
        """The newest documents of all users first. Without their names and their content."""
        query = select(
            Document.id,
            Document.owner_id,
            User.email,
            Document.type,
            Document.size_bytes,
            Document.status,
            Document.created_at,
        ).join(User, User.id == Document.owner_id)
        if after is not None:
            query = query.where(tuple_(Document.created_at, Document.id) < after)
        rows = await self._session.execute(
            query.order_by(Document.created_at.desc(), Document.id.desc()).limit(limit)
        )
        return [DocumentRow(*row) for row in rows]
