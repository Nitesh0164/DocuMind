"""The numbers of the admin page. Read only: nothing here changes anything.

Who may call this is decided in the route, by require_admin(). This service trusts its
caller, like every other service.
"""

from datetime import timedelta
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import ContentType, DeletionStatus, DocumentStatus
from app.repositories.admin import AdminRepository, Costs, DocumentGroup
from app.schemas.admin import (
    AdminCleanupCounts,
    AdminCleanupListResponse,
    AdminCleanupResponse,
    AdminCosts,
    AdminDailyCosts,
    AdminDailyCostsResponse,
    AdminDocumentListResponse,
    AdminDocumentResponse,
    AdminStatusGroup,
    AdminSummaryResponse,
    AdminTypeGroup,
    AdminUserListResponse,
    AdminUserResponse,
)
from app.services.cursors import decode_cursor, encode_cursor

_NOTHING = DocumentGroup(documents=0, size_bytes=0)
_NO_COSTS = Costs(
    recorded_usd=Decimal(0),
    estimated_usd=Decimal(0),
    model_calls=0,
    estimated_calls=0,
    cache_hits=0,
)


class AdminService:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def summary(self) -> AdminSummaryResponse:
        async with self._session_factory() as session:
            repository = AdminRepository(session)
            users = await repository.count_users()
            by_status = await repository.documents_by_status()
            by_type = await repository.documents_by_type()
            costs = await repository.costs()
        return AdminSummaryResponse(
            users=users,
            documents=sum(group.documents for group in by_status.values()),
            storage_bytes=sum(group.size_bytes for group in by_status.values()),
            # Every status and type is listed, so the page needs no "if it is missing".
            by_status=[
                AdminStatusGroup(
                    status=status,
                    documents=by_status.get(status, _NOTHING).documents,
                    size_bytes=by_status.get(status, _NOTHING).size_bytes,
                )
                for status in DocumentStatus
            ],
            by_type=[
                AdminTypeGroup(
                    type=kind,
                    documents=by_type.get(kind, _NOTHING).documents,
                    size_bytes=by_type.get(kind, _NOTHING).size_bytes,
                )
                for kind in ContentType
            ],
            costs=AdminCosts.model_validate(costs),
        )

    async def daily_costs(self, days: int) -> AdminDailyCostsResponse:
        """One entry for each of the last `days` days, today first. A day without calls has 0."""
        async with self._session_factory() as session:
            today, by_day = await AdminRepository(session).daily_costs(days)
        wanted = [today - timedelta(days=back) for back in range(days)]
        return AdminDailyCostsResponse(
            days=[
                AdminDailyCosts(
                    day=day, **AdminCosts.model_validate(by_day.get(day, _NO_COSTS)).model_dump()
                )
                for day in wanted
            ]
        )

    async def list_users(self, limit: int, cursor: str | None) -> AdminUserListResponse:
        """One page, the newest accounts first. Raises InvalidCursorError."""
        after = None if cursor is None else decode_cursor(cursor)
        async with self._session_factory() as session:
            repository = AdminRepository(session)
            # One more than needed, to know if there is another page.
            found = await repository.list_users(limit + 1, after=after)
            total = await repository.count_users()
        page = found[:limit]
        return AdminUserListResponse(
            items=[AdminUserResponse.model_validate(user) for user in page],
            next_cursor=(
                encode_cursor(page[-1].created_at, page[-1].id) if len(found) > limit else None
            ),
            total=total,
        )

    async def list_cleanups(self, limit: int) -> AdminCleanupListResponse:
        """How far the clean-up after deleted documents is, and those that are not done."""
        async with self._session_factory() as session:
            repository = AdminRepository(session)
            counts = await repository.cleanups_by_status()
            found = await repository.list_open_cleanups(limit)
        return AdminCleanupListResponse(
            counts=AdminCleanupCounts(
                pending=counts.get(DeletionStatus.PENDING, 0),
                confirming=counts.get(DeletionStatus.CONFIRMING, 0),
                verified=counts.get(DeletionStatus.VERIFIED, 0),
                failed=counts.get(DeletionStatus.FAILED, 0),
            ),
            items=[AdminCleanupResponse.model_validate(row) for row in found],
        )

    async def list_documents(self, limit: int, cursor: str | None) -> AdminDocumentListResponse:
        """One page, the newest documents of all users first. Raises InvalidCursorError."""
        after = None if cursor is None else decode_cursor(cursor)
        async with self._session_factory() as session:
            repository = AdminRepository(session)
            found = await repository.list_documents(limit + 1, after=after)
            total = await repository.count_documents()
        page = found[:limit]
        return AdminDocumentListResponse(
            items=[AdminDocumentResponse.model_validate(document) for document in page],
            next_cursor=(
                encode_cursor(page[-1].created_at, page[-1].id) if len(found) > limit else None
            ),
            total=total,
        )
