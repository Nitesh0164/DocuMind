"""A demo account that many people share, with the real login and the real PostgreSQL.
OpenAI is a fake."""

import io
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient, Response
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine

from app.api.dependencies import get_chat_service, get_document_service
from app.core.config import get_settings
from app.main import create_app
from app.models import ChatSession, Message, MessageRole, User, UserRole
from app.repositories.user import UserRepository
from app.services.auth import AuthService
from app.services.documents import DocumentService
from app.services.visitor_chats import VisitorChats
from app.storage.local import LocalStorage
from tests.files import make_pdf
from tests.integration.conftest import Sessions
from tests.integration.test_chat import Setup, read_done
from tests.integration.test_documents import FakeQueue, Headers
from tests.llm_fakes import FakeOpenAI, StreamedAnswer

pytestmark = pytest.mark.integration

DEMO = "demo@example.com"
PASSWORD = "correct horse battery"  # noqa: S105 - made up
CHAT = "/api/v1/chat"
CHATS = "/api/v1/chat/sessions"
DOCUMENTS = "/api/v1/documents"


class World:
    def __init__(self, engine: AsyncEngine, sessions: Sessions, folder: Path) -> None:
        self.sessions = sessions
        self.setup = Setup(sessions)
        self.openai = FakeOpenAI(*[StreamedAnswer("Cats [1].").response() for _ in range(8)])
        self.documents = DocumentService(
            sessions, LocalStorage(folder / "uploads"), FakeQueue(), get_settings()
        )
        self.api: FastAPI = create_app()
        self.api.state.engine, self.api.state.session_factory = engine, sessions
        chat = self.setup.service(self.openai)
        self.api.dependency_overrides[get_chat_service] = lambda: chat
        self.api.dependency_overrides[get_document_service] = lambda: self.documents
        self.client = AsyncClient(
            transport=ASGITransport(app=self.api, raise_app_exceptions=False),
            base_url="http://test",
        )

    async def account(self, email: str, role: UserRole) -> User:
        """Made as the owner makes it: with the service, not with the registration form."""
        async with self.sessions() as session:
            auth = AuthService(UserRepository(session), session, get_settings())
            return await auth.create_account("Anna Muster", email, SecretStr(PASSWORD), role)

    async def tokens(self, email: str) -> dict[str, str]:
        answer = await self.client.post(
            "/api/v1/auth/login", json={"email": email, "password": PASSWORD}
        )
        tokens: dict[str, str] = answer.json()
        return tokens

    async def login(self, email: str = DEMO) -> Headers:
        return {"Authorization": f"Bearer {(await self.tokens(email))['access_token']}"}

    async def ask(self, who: Headers, session_id: str | None = None) -> Response:
        body = {"question": "Why?"} | ({"session_id": session_id} if session_id else {})
        return await self.client.post(CHAT, json=body, headers=who)

    async def new_chat(self, who: Headers) -> str:
        return str(read_done(await self.ask(who))["session_id"])

    async def listed(self, who: Headers) -> list[str]:
        answer = await self.client.get(CHATS, headers=who)
        return [item["id"] for item in answer.json()["items"]]


@pytest.fixture
async def world(engine: AsyncEngine, sessions: Sessions, tmp_path: Path) -> AsyncIterator[World]:
    world = World(engine, sessions, tmp_path)
    async with world.client:
        yield world


def problem(response: Response) -> tuple[int, str]:
    return response.status_code, response.json()["code"]


# --- chats ---


async def test_two_logins_of_the_demo_account_never_see_the_chats_of_each_other(
    world: World,
) -> None:
    await world.account(DEMO, UserRole.DEMO)
    first, second = await world.login(), await world.login()

    hers = await world.new_chat(first)
    his = await world.new_chat(second)

    assert await world.listed(first) == [hers]
    assert await world.listed(second) == [his]
    foreign = await world.client.get(f"{CHATS}/{hers}", headers=second)
    unknown = await world.client.get(f"{CHATS}/{uuid4()}", headers=second)
    # The same answer as for a chat that does not exist: it does not say "exists".
    assert problem(foreign) == problem(unknown) == (404, "chat_not_found")
    assert foreign.json()["message"] == unknown.json()["message"]
    own = await world.client.get(f"{CHATS}/{hers}", headers=first)
    assert [message["role"] for message in own.json()["messages"]] == ["user", "assistant"]


async def test_a_login_cannot_write_into_the_chat_of_another_login(world: World) -> None:
    await world.account(DEMO, UserRole.DEMO)
    first, second = await world.login(), await world.login()
    hers = await world.new_chat(first)
    asked_before = len(world.openai.requests)

    answer = await world.ask(second, session_id=hers)

    assert problem(answer) == (404, "chat_not_found")
    assert len(world.openai.requests) == asked_before  # refused before anything was bought
    assert len(await world.setup.messages()) == 2  # still only her question and its answer


async def test_a_message_of_another_login_is_no_cursor(world: World) -> None:
    await world.account(DEMO, UserRole.DEMO)
    first, second = await world.login(), await world.login()
    hers, his = await world.new_chat(first), await world.new_chat(second)
    her_message = str((await world.setup.messages())[0].id)

    with_her_cursor = await world.client.get(
        f"{CHATS}/{his}", params={"cursor": her_message}, headers=second
    )

    assert with_her_cursor.status_code == 422
    assert hers not in with_her_cursor.text


async def test_a_login_keeps_its_chats_through_a_refresh_and_continues_them(world: World) -> None:
    await world.account(DEMO, UserRole.DEMO)
    tokens = await world.tokens(DEMO)
    before = {"Authorization": f"Bearer {tokens['access_token']}"}
    mine = await world.new_chat(before)

    renewed = await world.client.post(
        "/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]}
    )
    after = {"Authorization": f"Bearer {renewed.json()['access_token']}"}
    again = await world.ask(after, session_id=mine)

    assert read_done(again)["session_id"] == mine
    assert await world.listed(after) == [mine]
    assert len(await world.setup.messages()) == 4


async def test_chats_of_demo_logins_are_saved_under_their_login_and_others_under_none(
    world: World,
) -> None:
    await world.account(DEMO, UserRole.DEMO)
    await world.account("anna@example.com", UserRole.USER)
    await world.new_chat(await world.login())
    await world.new_chat(await world.login())
    await world.new_chat(await world.login("anna@example.com"))

    async with world.sessions() as session:
        rows = (
            await session.execute(
                select(User.role, ChatSession.visitor_id).join(
                    ChatSession, ChatSession.user_id == User.id
                )
            )
        ).all()

    visitors = [visitor for role, visitor in rows if role is UserRole.DEMO]
    assert len(set(visitors)) == 2
    assert None not in visitors
    assert [visitor for role, visitor in rows if role is UserRole.USER] == [None]


@pytest.mark.parametrize("role", [UserRole.USER, UserRole.ADMIN])
async def test_normal_account_has_one_history_for_all_its_logins(
    world: World, role: UserRole
) -> None:
    await world.account("anna@example.com", role)
    phone, laptop = await world.login("anna@example.com"), await world.login("anna@example.com")

    on_phone = await world.new_chat(phone)
    on_laptop = await world.new_chat(laptop)

    assert set(await world.listed(phone)) == set(await world.listed(laptop))
    assert set(await world.listed(phone)) == {on_phone, on_laptop}
    continued = await world.ask(laptop, session_id=on_phone)
    assert read_done(continued)["session_id"] == on_phone


async def test_demo_account_that_was_a_normal_one_does_not_show_its_old_chats(
    world: World,
) -> None:
    """Chats from before belong to no login. No visitor of the demo may read them."""
    await world.account(DEMO, UserRole.USER)
    old = await world.new_chat(await world.login())

    async with world.sessions() as session:
        (await session.scalars(select(User).where(User.email == DEMO))).one().role = UserRole.DEMO
        await session.commit()
    visitor = await world.login()

    assert await world.listed(visitor) == []
    assert problem(await world.client.get(f"{CHATS}/{old}", headers=visitor)) == (
        404,
        "chat_not_found",
    )


# --- chats of logins that have ended ---


async def add_chat(sessions: Sessions, user: User, *, visitor: UUID | None, age: timedelta) -> UUID:
    async with sessions() as session:
        chat = ChatSession(
            user_id=user.id, visitor_id=visitor, title="t", updated_at=datetime.now(UTC) - age
        )
        session.add(chat)
        await session.flush()
        session.add(Message(session_id=chat.id, role=MessageRole.USER, content="Why?"))
        await session.commit()
    return chat.id


async def test_only_chats_of_demo_logins_that_no_token_can_open_are_removed(
    world: World,
) -> None:
    demo = await world.account(DEMO, UserRole.DEMO)
    anna = await world.account("anna@example.com", UserRole.USER)
    week = timedelta(days=7, minutes=15)
    ended = await add_chat(world.sessions, demo, visitor=uuid4(), age=week + timedelta(minutes=1))
    alive = await add_chat(world.sessions, demo, visitor=uuid4(), age=week - timedelta(minutes=1))
    old_but_hers = await add_chat(world.sessions, anna, visitor=None, age=timedelta(days=400))

    removed = await VisitorChats(world.sessions).remove_ended(week)
    again = await VisitorChats(world.sessions).remove_ended(week)

    assert (removed, again) == (1, 0)
    assert {chat.id for chat in await world.setup.chats()} == {alive, old_but_hers}
    # The messages of the removed chat went with it.
    assert {message.session_id for message in await world.setup.messages()} == {
        alive,
        old_but_hers,
    }
    assert ended not in {chat.id for chat in await world.setup.chats()}


# --- documents ---


async def test_demo_account_reads_the_samples_but_cannot_upload_or_delete(world: World) -> None:
    demo = await world.account(DEMO, UserRole.DEMO)
    visitor = await world.login()
    # The owner gives the samples to the account, as `python -m app.manage seed` does.
    sample = io.BytesIO(make_pdf(["A page about cats."]))
    document, is_new = await world.documents.upload(demo.id, "sample.pdf", sample)
    assert is_new

    listed = await world.client.get(DOCUMENTS, headers=visitor)
    opened = await world.client.get(f"{DOCUMENTS}/{document.id}", headers=visitor)
    upload = await world.client.post(
        DOCUMENTS, files={"file": ("mine.pdf", make_pdf(["Private."]))}, headers=visitor
    )
    delete = await world.client.delete(f"{DOCUMENTS}/{document.id}", headers=visitor)

    assert [item["filename"] for item in listed.json()["items"]] == ["sample.pdf"]
    assert opened.status_code == 200
    assert problem(upload) == problem(delete) == (403, "demo_read_only")
    still = await world.client.get(DOCUMENTS, headers=visitor)
    assert still.json()["total"] == 1  # nothing was added, and the sample is still there


@pytest.mark.parametrize("role", [UserRole.ADMIN, UserRole.USER])
async def test_owner_and_normal_accounts_upload_and_delete_as_before(
    world: World, role: UserRole
) -> None:
    await world.account("owner@example.com", role)
    owner = await world.login("owner@example.com")

    upload = await world.client.post(
        DOCUMENTS, files={"file": ("mine.pdf", make_pdf(["Mine."]))}, headers=owner
    )
    delete = await world.client.delete(f"{DOCUMENTS}/{upload.json()['id']}", headers=owner)

    assert (upload.status_code, delete.status_code) == (201, 204)
    assert (await world.client.get(DOCUMENTS, headers=owner)).json()["total"] == 0


async def test_me_tells_the_page_that_the_account_is_a_demo(world: World) -> None:
    await world.account(DEMO, UserRole.DEMO)

    me = await world.client.get("/api/v1/auth/me", headers=await world.login())

    assert me.json()["role"] == "demo"
    assert "visitor" not in me.text  # the number of the login is nobody's business
