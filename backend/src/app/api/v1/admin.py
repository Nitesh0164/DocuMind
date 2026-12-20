"""Numbers about all users, for admins only: /api/v1/admin/...

Read only. There is no route here that changes a user, a role or a document.
Every route asks for AdminUser. Without a login that is a 401, and with the login of a
normal user a 403. tests/test_admin_routes.py checks it for every path of this file.
"""

from http import HTTPStatus
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.api.dependencies import AdminServiceDep, AdminUser
from app.api.rate_limits import GENERAL
from app.api.v1.auth import RATE_LIMITED, errors
from app.core.logging import get_logger
from app.schemas.admin import (
    AdminCleanupListResponse,
    AdminDailyCostsResponse,
    AdminDocumentListResponse,
    AdminSummaryResponse,
    AdminUserListResponse,
)

logger = get_logger(__name__)

_NOT_ALLOWED = errors(HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN)
_BAD_PAGE = errors(HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN, HTTPStatus.UNPROCESSABLE_ENTITY)
Limit = Annotated[int, Query(ge=1, le=100)]
Cursor = Annotated[str | None, Query(max_length=200)]

router = APIRouter(prefix="/admin", tags=["admin"], responses=RATE_LIMITED)


@router.get("/summary", dependencies=[Depends(GENERAL)], responses=_NOT_ALLOWED)
async def get_summary(admin: AdminUser, service: AdminServiceDep) -> AdminSummaryResponse:
    """How many users and documents there are, how much they store, and what the models
    have cost so far."""
    logger.info("admin_read", what="summary", admin_id=str(admin.id))
    return await service.summary()


@router.get("/costs/daily", dependencies=[Depends(GENERAL)], responses=_BAD_PAGE)
async def get_daily_costs(
    admin: AdminUser,
    service: AdminServiceDep,
    days: Annotated[int, Query(ge=1, le=90)] = 30,
) -> AdminDailyCostsResponse:
    """The costs of each of the last days, today first. A day is a day in UTC.

    `recorded_usd` is known exactly. `estimated_usd` is an upper limit for calls whose real
    cost is not known. `cache_hits` counts answers that cost nothing.
    """
    logger.info("admin_read", what="daily_costs", admin_id=str(admin.id))
    return await service.daily_costs(days)


@router.get("/users", dependencies=[Depends(GENERAL)], responses=_BAD_PAGE)
async def list_users(
    admin: AdminUser, service: AdminServiceDep, limit: Limit = 20, cursor: Cursor = None
) -> AdminUserListResponse:
    """The accounts, the newest first, one page at a time.

    Send `next_cursor` as `cursor` to get the next page. It is null on the last one.
    """
    logger.info("admin_read", what="users", admin_id=str(admin.id))
    return await service.list_users(limit, cursor)


@router.get("/documents", dependencies=[Depends(GENERAL)], responses=_BAD_PAGE)
async def list_documents(
    admin: AdminUser, service: AdminServiceDep, limit: Limit = 20, cursor: Cursor = None
) -> AdminDocumentListResponse:
    """The documents of all users, the newest first, one page at a time.

    Only what the system knows about them: owner, type, size and status. Not their names
    and not their content.
    """
    logger.info("admin_read", what="documents", admin_id=str(admin.id))
    return await service.list_documents(limit, cursor)


@router.get("/cleanups", dependencies=[Depends(GENERAL)], responses=_BAD_PAGE)
async def list_cleanups(
    admin: AdminUser, service: AdminServiceDep, limit: Limit = 50
) -> AdminCleanupListResponse:
    """How far the clean-up after deleted documents is.

    A deleted document is gone from the app at once. Its file and its vectors are erased
    by a worker afterwards. `counts` says how many are in each state. `items` lists those
    that are not verified yet, the failed ones first: IDs, attempts and a short reason,
    but no storage key, no file name and no content.
    """
    logger.info("admin_read", what="cleanups", admin_id=str(admin.id))
    return await service.list_cleanups(limit)
