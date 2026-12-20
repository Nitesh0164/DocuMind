"""The admin page's numbers with the real PostgreSQL, through the API and its real login."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncEngine

from app.main import create_app
from app.models import (
    ChatSession,
    ContentType,
    DeletionStatus,
    Document,
    DocumentDeletion,
    DocumentStatus,
    Message,
    MessageRole,
    UsageLog,
    User,
    UserRole,
)
from tests.integration.conftest import Sessions
from tests.integration.test_documents import PASSWORD, Headers, login

pytestmark = pytest.mark.integration

URL = "/api/v1/admin"
PATHS = ("/summary", "/costs/daily", "/users", "/documents", "/cleanups")
ZERO = {
    "recorded_usd": "0",
    "estimated_usd": "0",
    "model_calls": 0,
    "estimated_calls": 0,
    "cache_hits": 0,
}


def noon(days_ago: int) -> datetime:
    """The middle of a day in UTC, so many days before today."""
    today = datetime.now(UTC).date()
    return datetime.combine(today - timedelta(days=days_ago), time(12), UTC)


class World:
    def __init__(self, client: AsyncClient, sessions: Sessions) -> None:
        self.client = client
        self.sessions = sessions

    async def user(self, email: str) -> tuple[Headers, UUID]:
        headers = await login(self.client, email)
        async with self.sessions() as session:
            user_id = (await session.scalars(select(User.id).where(User.email == email))).one()
        return headers, user_id

    async def admin(self, email: str = "admin@example.com") -> tuple[Headers, UUID]:
        headers, user_id = await self.user(email)
        await self.change(user_id, role=UserRole.ADMIN)
        return headers, user_id

    async def change(self, user_id: UUID, **values: Any) -> None:  # noqa: ANN401
        async with self.sessions() as session:
            await session.execute(update(User).where(User.id == user_id).values(**values))
            await session.commit()

    async def add_document(
        self,
        owner_id: UUID,
        size: int,
        status: DocumentStatus = DocumentStatus.READY,
        type: ContentType = ContentType.PDF,
        *,
        minutes_ago: int = 0,
        filename: str = "report.pdf",
    ) -> UUID:
        document = Document(
            id=uuid4(),
            owner_id=owner_id,
            filename=filename,
            type=type,
            size_bytes=size,
            file_hash=uuid4().hex * 2,
            storage_key=f"{owner_id}/{uuid4()}",
            status=status,
            claim_id=None if status in (DocumentStatus.QUEUED, DocumentStatus.FAILED) else uuid4(),
            claimed_until=noon(0) if status is DocumentStatus.PROCESSING else None,
            error_message="It has a password." if status is DocumentStatus.FAILED else None,
            created_at=noon(1) - timedelta(minutes=minutes_ago),
        )
        async with self.sessions() as session:
            session.add(document)
            await session.commit()
        return document.id

    async def add_usage(
        self,
        user_id: UUID | None,
        cost: str,
        *,
        at: datetime | None = None,
        estimate: bool = False,
        operation: str = "chat",
        provider: str = "openai",
    ) -> None:
        row = UsageLog(
            user_id=user_id,
            operation=operation,
            provider=provider,
            model="gpt-6-luna",
            input_tokens=0 if provider == "cache" else 100,
            output_tokens=0 if provider == "cache" else 10,
            cost_usd=Decimal(cost),
            is_estimate=estimate,
            latency_ms=5,
            created_at=at or noon(0),
        )
        async with self.sessions() as session:
            session.add(row)
            await session.commit()

    async def add_cache_hit(self, user_id: UUID, at: datetime | None = None) -> None:
        await self.add_usage(user_id, "0", at=at, operation="chat_cached", provider="cache")

    async def get(self, path: str, headers: Headers, **query: str | int) -> dict[str, Any]:
        response = await self.client.get(URL + path, params=query, headers=headers)
        assert response.status_code == 200, response.text
        body: dict[str, Any] = response.json()
        return body


@pytest.fixture
async def world(engine: AsyncEngine, sessions: Sessions) -> AsyncIterator[World]:
    api = create_app()
    api.state.engine, api.state.session_factory = engine, sessions
    transport = ASGITransport(app=api, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield World(client, sessions)


# --- Who gets in ---


async def test_only_an_admin_gets_in_and_the_role_is_read_at_every_request(world: World) -> None:
    admin, admin_id = await world.admin()
    user, user_id = await world.user("user@example.com")

    for path in PATHS:
        without = await world.client.get(URL + path)
        refused = await world.client.get(URL + path, headers=user)
        allowed = await world.client.get(URL + path, headers=admin)
        forged = await world.client.get(URL + path, headers=user, params={"role": "admin"})

        assert (without.status_code, without.json()["code"]) == (401, "not_authenticated"), path
        assert (refused.status_code, refused.json()["code"]) == (403, "permission_denied"), path
        assert forged.status_code == 403, path
        assert allowed.status_code == 200, path

    # The token does not carry the role. So the same tokens follow the database at once.
    await world.change(admin_id, role=UserRole.USER)
    await world.change(user_id, role=UserRole.ADMIN)
    for path in PATHS:
        assert (await world.client.get(URL + path, headers=admin)).status_code == 403, path
        assert (await world.client.get(URL + path, headers=user)).status_code == 200, path

    await world.change(user_id, is_active=False)  # an admin who was switched off
    for path in PATHS:
        assert (await world.client.get(URL + path, headers=user)).status_code == 401, path


async def test_normal_user_cannot_make_themselves_an_admin_through_the_api(world: World) -> None:
    account = {
        "email": "eve@example.com",
        "password": PASSWORD,
        "full_name": "Eve",
        "role": "admin",
    }

    registered = await world.client.post("/api/v1/auth/register", json=account)

    if registered.status_code == 201:  # the extra field was ignored
        assert registered.json()["role"] == "user"
    else:  # or refused
        assert registered.status_code == 422
    async with world.sessions() as session:
        roles = list(await session.scalars(select(User.role)))
    assert UserRole.ADMIN not in roles


# --- The summary ---


async def test_empty_system_shows_zeros_for_everything(world: World) -> None:
    admin, _ = await world.admin()

    summary = await world.get("/summary", admin)

    assert (summary["users"], summary["documents"], summary["storage_bytes"]) == (1, 0, 0)
    assert summary["costs"] == ZERO
    assert summary["by_status"] == [
        {"status": status, "documents": 0, "size_bytes": 0}
        for status in ("queued", "processing", "ready", "failed")
    ]
    assert [group["type"] for group in summary["by_type"]] == ["pdf", "image", "video"]


async def test_summary_counts_users_documents_storage_and_costs_of_everybody(
    world: World,
) -> None:
    admin, admin_id = await world.admin()
    _, anna = await world.user("anna@example.com")
    _, ben = await world.user("ben@example.com")
    await world.add_document(anna, 1000)
    await world.add_document(anna, 200, DocumentStatus.FAILED)
    await world.add_document(anna, 30, DocumentStatus.QUEUED, ContentType.IMAGE)
    await world.add_document(ben, 4, DocumentStatus.PROCESSING, ContentType.VIDEO)
    await world.add_document(admin_id, 50_000, type=ContentType.VIDEO)
    await world.add_usage(anna, "0.00030000")
    await world.add_usage(ben, "0.00001200", operation="embedding")
    await world.add_usage(ben, "0.00500000", estimate=True)  # the highest it can have cost
    await world.add_usage(anna, "0", provider="local")  # a free model is still a call
    await world.add_usage(None, "0.10000000")  # of a user who was deleted since
    await world.add_cache_hit(anna)
    await world.add_cache_hit(ben)

    summary = await world.get("/summary", admin)

    assert (summary["users"], summary["documents"]) == (3, 5)
    assert summary["storage_bytes"] == 51_234
    assert summary["by_status"] == [
        {"status": "queued", "documents": 1, "size_bytes": 30},
        {"status": "processing", "documents": 1, "size_bytes": 4},
        {"status": "ready", "documents": 2, "size_bytes": 51_000},
        {"status": "failed", "documents": 1, "size_bytes": 200},
    ]
    assert summary["by_type"] == [
        {"type": "pdf", "documents": 2, "size_bytes": 1200},
        {"type": "image", "documents": 1, "size_bytes": 30},
        {"type": "video", "documents": 2, "size_bytes": 50_004},
    ]
    costs = summary["costs"]
    # Known costs and upper limits are two sums. The estimate is in neither twice.
    assert Decimal(costs["recorded_usd"]) == Decimal("0.100312")
    assert Decimal(costs["estimated_usd"]) == Decimal("0.005")
    # Five calls of a model. The two answers from the cache are counted apart, and add 0.
    assert (costs["model_calls"], costs["estimated_calls"], costs["cache_hits"]) == (5, 1, 2)


# --- The costs of each day ---


async def test_daily_costs_have_every_day_of_the_last_thirty_and_today_first(
    world: World,
) -> None:
    admin, _ = await world.admin()
    _, anna = await world.user("anna@example.com")
    today = datetime.now(UTC).date()
    start_of_today = datetime.combine(today, time(0), UTC)
    await world.add_usage(anna, "0.00010000")
    await world.add_usage(anna, "0.00020000", estimate=True)
    await world.add_cache_hit(anna)
    await world.add_usage(anna, "0.00000001", at=start_of_today)  # the first moment of today
    await world.add_usage(anna, "0.00300000", at=start_of_today - timedelta(microseconds=1))
    await world.add_cache_hit(anna, at=noon(1))
    await world.add_cache_hit(anna, at=noon(1))
    await world.add_usage(anna, "0.04000000", at=noon(29))  # the oldest day that is shown
    await world.add_usage(anna, "5.00000000", at=noon(30))  # one day too old
    await world.add_usage(None, "0.00000002", at=noon(2), estimate=True)

    days = (await world.get("/costs/daily", admin))["days"]

    assert [day["day"] for day in days] == [
        (today - timedelta(days=back)).isoformat() for back in range(30)
    ]

    def numbers(day: dict[str, Any]) -> tuple[Decimal, Decimal, int, int, int]:
        return (
            Decimal(day["recorded_usd"]),
            Decimal(day["estimated_usd"]),
            day["model_calls"],
            day["estimated_calls"],
            day["cache_hits"],
        )

    assert numbers(days[0]) == (Decimal("0.00010001"), Decimal("0.0002"), 3, 1, 1)
    assert numbers(days[1]) == (Decimal("0.003"), Decimal(0), 1, 0, 2)
    assert numbers(days[2]) == (Decimal(0), Decimal("0.00000002"), 1, 1, 0)
    assert numbers(days[29]) == (Decimal("0.04"), Decimal(0), 1, 0, 0)
    for day in days[3:29]:  # a day on which nothing happened is there, with zeros
        assert {key: day[key] for key in ZERO} == ZERO
    total = sum(Decimal(day["recorded_usd"]) for day in days)
    assert total == Decimal("0.04310001")  # without the five dollars of the day before


async def test_fewer_days_can_be_asked_for(world: World) -> None:
    admin, _ = await world.admin()
    await world.add_usage(None, "0.5", at=noon(7))

    week = (await world.get("/costs/daily", admin, days=7))["days"]
    longer = (await world.get("/costs/daily", admin, days=8))["days"]

    assert (len(week), len(longer)) == (7, 8)
    assert all(Decimal(day["recorded_usd"]) == 0 for day in week)
    assert Decimal(longer[7]["recorded_usd"]) == Decimal("0.5")


# --- The lists ---


async def read_all(world: World, path: str, headers: Headers, limit: int) -> list[list[Any]]:
    """Follow the cursors to the end. Returns the items of each page."""
    pages: list[list[Any]] = []
    cursor: str | None = None
    for _ in range(50):
        query: dict[str, str | int] = {"limit": limit}
        if cursor is not None:
            query["cursor"] = cursor
        page = await world.get(path, headers, **query)
        pages.append(page["items"])
        cursor = page["next_cursor"]
        if cursor is None:
            return pages
    raise AssertionError("the pages never end")


async def test_users_come_in_pages_with_what_each_one_holds_and_has_cost(world: World) -> None:
    admin, admin_id = await world.admin()
    _, anna = await world.user("anna@example.com")
    _, ben = await world.user("ben@example.com")
    await world.change(ben, is_active=False)
    await world.add_document(anna, 1000)
    await world.add_document(anna, 200, DocumentStatus.FAILED)
    await world.add_document(ben, 4)
    await world.add_usage(anna, "0.00030000")
    await world.add_usage(anna, "0.00000002")
    await world.add_usage(anna, "0.00500000", estimate=True)
    await world.add_cache_hit(anna)
    await world.add_usage(ben, "0.00700000", estimate=True)

    pages = await read_all(world, "/users", admin, limit=2)
    first = await world.get("/users", admin, limit=2)

    assert [len(page) for page in pages] == [2, 1]
    assert first["total"] == 3
    users = [user for page in pages for user in page]
    assert [user["id"] for user in users] == [str(ben), str(anna), str(admin_id)]  # newest first
    assert users[1] == {
        "id": str(anna),
        "email": "anna@example.com",
        "full_name": "Anna Muster",
        "role": "user",
        "is_active": True,
        "created_at": users[1]["created_at"],
        "documents": 2,
        "storage_bytes": 1200,
        "recorded_usd": "0.00030002",
        "estimated_usd": "0.00500000",
    }
    assert (users[0]["is_active"], users[0]["documents"], users[0]["storage_bytes"]) == (
        False,
        1,
        4,
    )
    assert (Decimal(users[0]["recorded_usd"]), Decimal(users[0]["estimated_usd"])) == (
        Decimal(0),
        Decimal("0.007"),
    )
    assert (users[2]["role"], users[2]["documents"], users[2]["recorded_usd"]) == ("admin", 0, "0")


async def test_documents_of_all_users_come_in_pages_without_their_names(world: World) -> None:
    admin, admin_id = await world.admin()
    _, anna = await world.user("anna@example.com")
    newest = await world.add_document(anna, 1000, DocumentStatus.FAILED, minutes_ago=1)
    middle = await world.add_document(admin_id, 30, type=ContentType.IMAGE, minutes_ago=2)
    oldest = await world.add_document(anna, 4, DocumentStatus.QUEUED, minutes_ago=3)

    pages = await read_all(world, "/documents", admin, limit=2)
    first = await world.get("/documents", admin, limit=2)

    assert [len(page) for page in pages] == [2, 1]
    assert first["total"] == 3
    documents = [document for page in pages for document in page]
    assert [document["id"] for document in documents] == [str(newest), str(middle), str(oldest)]
    assert documents[0] == {
        "id": str(newest),
        "owner_id": str(anna),
        "owner_email": "anna@example.com",
        "type": "pdf",
        "size_bytes": 1000,
        "status": "failed",
        "created_at": documents[0]["created_at"],
    }
    assert documents[1]["owner_email"] == "admin@example.com"


async def test_lists_refuse_a_cursor_that_is_not_one(world: World) -> None:
    admin, _ = await world.admin()

    for path in ("/users", "/documents"):
        response = await world.client.get(URL + path, params={"cursor": "x"}, headers=admin)
        assert (response.status_code, response.json()["code"]) == (422, "invalid_cursor"), path


# --- What an admin is never shown ---


async def test_no_admin_answer_holds_a_password_a_token_a_file_name_or_a_chat(
    world: World,
) -> None:
    admin, _ = await world.admin()
    user_headers, anna = await world.user("anna@example.com")
    await world.add_document(anna, 1000, DocumentStatus.FAILED, filename="SECRET-NAME.pdf")
    async with world.sessions() as session:
        chat = ChatSession(user_id=anna, title="SECRET-TITLE")
        session.add(chat)
        await session.flush()
        session.add(Message(session_id=chat.id, role=MessageRole.USER, content="SECRET-QUESTION"))
        session.add(
            Message(session_id=chat.id, role=MessageRole.ASSISTANT, content="SECRET-ANSWER")
        )
        await session.commit()
        hashes = [value for value in await session.scalars(select(User.password_hash)) if value]
        assert len(hashes) >= 2  # everybody here has a password
        keys = list(await session.scalars(select(Document.storage_key)))
        file_hashes = list(await session.scalars(select(Document.file_hash)))
    await world.add_usage(anna, "0.0003")

    answers = ""
    for path in PATHS:
        response = await world.client.get(URL + path, params={"limit": 100}, headers=admin)
        assert response.status_code == 200, path
        answers += response.text

    assert "anna@example.com" in answers  # the answers are really about her
    token = user_headers["Authorization"].removeprefix("Bearer ")
    for private in ("SECRET", PASSWORD, token, "It has a password.", *hashes, *keys, *file_hashes):
        assert private not in answers, private[:12]
    for word in ("password", "token", "filename", "storage_key", "content", "message", "title"):
        assert word not in answers.lower(), word


async def test_reading_the_admin_pages_changes_nothing(world: World) -> None:
    admin, _ = await world.admin()
    _, anna = await world.user("anna@example.com")
    await world.add_document(anna, 1000)
    await world.add_usage(anna, "0.0003")

    async def state() -> list[Any]:
        async with world.sessions() as session:
            users = (await session.execute(select(User.id, User.role, User.updated_at))).all()
            documents = (await session.execute(select(Document.id, Document.updated_at))).all()
            usage = (await session.execute(select(UsageLog.id, UsageLog.cost_usd))).all()
        return [sorted(users), sorted(documents), sorted(usage)]

    before = await state()
    for path in PATHS:
        await world.get(path, admin)

    assert await state() == before  # not even a usage row for the admin's own visit


# --- Clean-up after deleted documents ---


async def test_cleanups_are_counted_and_the_open_ones_are_listed_without_private_data(
    world: World,
) -> None:
    admin, _ = await world.admin()
    _, owner = await world.user("anna@example.com")
    rows = {
        "pending": DocumentDeletion(status=DeletionStatus.PENDING, created_at=noon(1)),
        "older": DocumentDeletion(status=DeletionStatus.PENDING, created_at=noon(3), attempts=2),
        "confirming": DocumentDeletion(status=DeletionStatus.CONFIRMING, created_at=noon(2)),
        "verified": DocumentDeletion(status=DeletionStatus.VERIFIED, created_at=noon(9), checks=4),
        "failed": DocumentDeletion(
            status=DeletionStatus.FAILED,
            created_at=noon(0),
            attempts=10,
            last_error="vectors_unavailable",
        ),
    }
    for row in rows.values():
        row.document_id = uuid4()
        row.owner_id = owner
        row.storage_key = f"{owner}/{row.document_id}"
    async with world.sessions() as session:
        session.add_all(rows.values())
        await session.commit()

    body = await world.get("/cleanups", admin)

    assert body["counts"] == {"pending": 2, "confirming": 1, "verified": 1, "failed": 1}
    # What needs somebody first, then what waits longest. Verified ones are only counted.
    assert [item["document_id"] for item in body["items"]] == [
        str(rows[name].document_id) for name in ("failed", "older", "confirming", "pending")
    ]
    failed = body["items"][0]
    assert (failed["status"], failed["attempts"], failed["last_error"]) == (
        "failed",
        10,
        "vectors_unavailable",
    )
    assert failed["owner_id"] == str(owner)
    # The storage key is made of two IDs with a slash. It is in no answer.
    assert f"{owner}/" not in str(body)
    assert "storage_key" not in str(body)
    assert len((await world.get("/cleanups", admin, limit=2))["items"]) == 2


async def test_no_cleanups_are_shown_as_zeros(world: World) -> None:
    admin, _ = await world.admin()

    body = await world.get("/cleanups", admin)

    assert body == {
        "counts": {"pending": 0, "confirming": 0, "verified": 0, "failed": 0},
        "items": [],
    }
