"""The admin routes without a database: who gets in, and what the API promises to show.

The numbers themselves are tested with the real PostgreSQL in integration/test_admin.py.
"""

from collections.abc import AsyncIterator
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any
from uuid import uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.api.dependencies import get_admin_service, get_current_user, get_session
from app.main import create_app
from app.models import ContentType, DeletionStatus, DocumentStatus, User, UserRole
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

PREFIX = "/api/v1/admin"
NOW = datetime(2026, 12, 19, 12, tzinfo=UTC)
COSTS = AdminCosts(
    recorded_usd=Decimal("0.00031200"),
    estimated_usd=Decimal("0.00000031"),
    model_calls=4,
    estimated_calls=1,
    cache_hits=2,
)
# What must never be a field of an answer of the admin routes.
PRIVATE_WORDS = (
    "password",
    "hash",
    "token",
    "secret",
    "filename",
    "file_name",
    "storage_key",
    "content",
    "text",
    "question",
    "answer",
    "message",
    "title",
    "sources",
)


class FakeAdmin:
    def __init__(self) -> None:
        self.calls: list[tuple[Any, ...]] = []

    async def summary(self) -> AdminSummaryResponse:
        self.calls.append(("summary",))
        return AdminSummaryResponse(
            users=2,
            documents=3,
            storage_bytes=4096,
            by_status=[AdminStatusGroup(status=DocumentStatus.READY, documents=3, size_bytes=4096)],
            by_type=[AdminTypeGroup(type=ContentType.PDF, documents=3, size_bytes=4096)],
            costs=COSTS,
        )

    async def daily_costs(self, days: int) -> AdminDailyCostsResponse:
        self.calls.append(("daily_costs", days))
        return AdminDailyCostsResponse(
            days=[AdminDailyCosts(day=date(2026, 12, 19), **COSTS.model_dump())]
        )

    async def list_users(self, limit: int, cursor: str | None) -> AdminUserListResponse:
        self.calls.append(("users", limit, cursor))
        user = AdminUserResponse(
            id=uuid4(),
            email="anna@example.com",
            full_name=None,
            role=UserRole.USER,
            is_active=True,
            created_at=NOW,
            documents=3,
            storage_bytes=4096,
            recorded_usd=Decimal("0.00031200"),
            estimated_usd=Decimal(0),
        )
        return AdminUserListResponse(items=[user], next_cursor="next", total=2)

    async def list_cleanups(self, limit: int) -> AdminCleanupListResponse:
        self.calls.append(("cleanups", limit))
        cleanup = AdminCleanupResponse(
            document_id=uuid4(),
            owner_id=uuid4(),
            status=DeletionStatus.FAILED,
            attempts=10,
            last_error="vectors_unavailable",
            created_at=NOW,
            updated_at=NOW,
            next_attempt_at=NOW,
        )
        counts = AdminCleanupCounts(pending=1, confirming=0, verified=7, failed=1)
        return AdminCleanupListResponse(counts=counts, items=[cleanup])

    async def list_documents(self, limit: int, cursor: str | None) -> AdminDocumentListResponse:
        self.calls.append(("documents", limit, cursor))
        document = AdminDocumentResponse(
            id=uuid4(),
            owner_id=uuid4(),
            owner_email="anna@example.com",
            type=ContentType.PDF,
            size_bytes=4096,
            status=DocumentStatus.FAILED,
            created_at=NOW,
        )
        return AdminDocumentListResponse(items=[document], next_cursor=None, total=1)


@pytest.fixture
def service() -> FakeAdmin:
    return FakeAdmin()


@pytest.fixture
def app(service: FakeAdmin) -> FastAPI:
    app = create_app()
    app.dependency_overrides[get_admin_service] = lambda: service
    app.dependency_overrides[get_session] = lambda: None
    return app


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client


def log_in(app: FastAPI, role: UserRole) -> None:
    app.dependency_overrides[get_current_user] = lambda: User(id=uuid4(), role=role)


def admin_routes(app: FastAPI) -> list[tuple[str, str]]:
    """Every method and path below /admin that the app really has, from its own description."""
    return [
        (method, path)
        for path, methods in app.openapi()["paths"].items()
        if path.startswith(PREFIX)
        for method in methods
    ]


def test_there_are_admin_routes_and_all_of_them_only_read(app: FastAPI) -> None:
    routes = admin_routes(app)

    assert sorted(path for _, path in routes) == [
        f"{PREFIX}/cleanups",
        f"{PREFIX}/costs/daily",
        f"{PREFIX}/documents",
        f"{PREFIX}/summary",
        f"{PREFIX}/users",
    ]
    # No route that could delete a user, change a role or edit anything.
    assert {method for method, _ in routes} == {"get"}
    assert not any("{" in path for _, path in routes)  # and none that opens one user's data


async def test_every_admin_route_refuses_a_request_without_a_login(
    app: FastAPI, client: AsyncClient, service: FakeAdmin
) -> None:
    for method, path in admin_routes(app):
        response = await client.request(method, path)

        assert response.status_code == 401, path
        assert response.json()["code"] == "not_authenticated", path
    assert service.calls == []


async def test_every_admin_route_refuses_a_normal_user_with_403(
    app: FastAPI, client: AsyncClient, service: FakeAdmin
) -> None:
    log_in(app, UserRole.USER)

    for method, path in admin_routes(app):
        response = await client.request(method, path)

        assert response.status_code == 403, path
        body = response.json()
        assert (body["code"], body["message"]) == ("permission_denied", "Admin access required")
        assert set(body) == {"code", "message", "request_id"}  # and nothing of the data
    assert service.calls == []  # nothing was read for them


async def test_every_admin_route_answers_an_admin_and_nobody_may_keep_a_copy(
    app: FastAPI, client: AsyncClient, service: FakeAdmin
) -> None:
    log_in(app, UserRole.ADMIN)

    for method, path in admin_routes(app):
        response = await client.request(method, path)

        assert response.status_code == 200, path
        assert response.headers["cache-control"] == "no-store", path
    assert len(service.calls) == len(admin_routes(app))


@pytest.mark.parametrize("method", ["post", "put", "patch", "delete"])
async def test_nothing_can_be_changed_through_the_admin_routes(
    app: FastAPI, client: AsyncClient, service: FakeAdmin, method: str
) -> None:
    log_in(app, UserRole.ADMIN)

    paths = ("/users", "/documents", "/summary", "/costs/daily", "/cleanups")
    for path in (*paths, f"/users/{uuid4()}", f"/cleanups/{uuid4()}"):
        response = await client.request(method, PREFIX + path, json={"role": "admin"})

        assert response.status_code in (404, 405), path
    assert service.calls == []


async def test_lists_come_in_pages_and_bad_questions_are_refused(
    app: FastAPI, client: AsyncClient, service: FakeAdmin
) -> None:
    log_in(app, UserRole.ADMIN)

    await client.get(f"{PREFIX}/users")
    await client.get(f"{PREFIX}/users", params={"limit": 100, "cursor": "abc"})
    await client.get(f"{PREFIX}/documents", params={"limit": 1})
    await client.get(f"{PREFIX}/costs/daily")
    await client.get(f"{PREFIX}/costs/daily", params={"days": 90})
    await client.get(f"{PREFIX}/cleanups")
    await client.get(f"{PREFIX}/cleanups", params={"limit": 100})

    assert service.calls == [
        ("users", 20, None),
        ("users", 100, "abc"),
        ("documents", 1, None),
        ("daily_costs", 30),  # thirty days unless asked
        ("daily_costs", 90),
        ("cleanups", 50),
        ("cleanups", 100),
    ]
    bad: list[tuple[str, dict[str, str | int]]] = [
        ("/users", {"limit": 0}),
        ("/users", {"limit": 101}),
        ("/documents", {"limit": 101}),
        ("/documents", {"cursor": "a" * 201}),
        ("/costs/daily", {"days": 0}),
        ("/costs/daily", {"days": 91}),
        ("/cleanups", {"limit": 0}),
        ("/cleanups", {"limit": 101}),
    ]
    for path, query in bad:
        response = await client.get(PREFIX + path, params=query)
        assert (response.status_code, response.json()["code"]) == (422, "validation_error"), query
    assert len(service.calls) == 7


async def test_cleanups_are_shown_with_ids_and_reasons_only(
    app: FastAPI, client: AsyncClient
) -> None:
    log_in(app, UserRole.ADMIN)

    body = (await client.get(f"{PREFIX}/cleanups")).json()

    assert body["counts"] == {"pending": 1, "confirming": 0, "verified": 7, "failed": 1}
    [item] = body["items"]
    assert set(item) == {
        "document_id",
        "owner_id",
        "status",
        "attempts",
        "last_error",
        "created_at",
        "updated_at",
        "next_attempt_at",
    }
    assert (item["status"], item["attempts"], item["last_error"]) == (
        "failed",
        10,
        "vectors_unavailable",
    )


async def test_money_is_sent_as_exact_text(app: FastAPI, client: AsyncClient) -> None:
    log_in(app, UserRole.ADMIN)

    costs = (await client.get(f"{PREFIX}/summary")).json()["costs"]

    assert costs == {
        "recorded_usd": "0.00031200",
        "estimated_usd": "0.00000031",  # and not "3.1E-7"
        "model_calls": 4,
        "estimated_calls": 1,
        "cache_hits": 2,
    }


def fields_of(schema: dict[str, Any], schemas: dict[str, Any], seen: set[str]) -> set[str]:
    """Every field name that an answer of this shape can have, also inside lists."""
    if "$ref" in schema:
        name = schema["$ref"].rsplit("/", 1)[-1]
        if name in seen:
            return set()
        seen.add(name)
        return fields_of(schemas[name], schemas, seen)
    found: set[str] = set()
    for name, part in schema.get("properties", {}).items():
        found |= {name} | fields_of(part, schemas, seen)
    for key in ("items", "additionalProperties"):
        if isinstance(schema.get(key), dict):
            found |= fields_of(schema[key], schemas, seen)
    for key in ("anyOf", "allOf", "oneOf"):
        for part in schema.get(key, []):
            found |= fields_of(part, schemas, seen)
    return found


def test_no_answer_of_an_admin_route_has_a_field_for_something_private(app: FastAPI) -> None:
    """Read from the description of the API, so a field that is added later is seen too."""
    description = app.openapi()
    schemas = description["components"]["schemas"]
    fields: set[str] = set()
    for method, path in admin_routes(app):
        answer = description["paths"][path][method]["responses"]["200"]
        fields |= fields_of(answer["content"]["application/json"]["schema"], schemas, set())

    assert {"email", "recorded_usd", "estimated_usd", "cache_hits", "size_bytes"} <= fields
    assert {"last_error", "attempts", "verified", "next_attempt_at"} <= fields
    for field in sorted(fields):
        assert not any(word in field.lower() for word in PRIVATE_WORDS), field
