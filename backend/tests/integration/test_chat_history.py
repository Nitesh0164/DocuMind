"""Reading conversations over HTTP, with the real login and the real PostgreSQL."""

import base64
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncEngine

from app.main import create_app
from app.models import ChatSession, Document, Message, MessageRole
from app.schemas.chat import ChatSource
from tests.integration.conftest import Sessions
from tests.integration.test_documents import Headers, login, make_row

pytestmark = pytest.mark.integration

URL = "/api/v1/chat/sessions"
NOW = datetime(2026, 12, 17, 10, 0, 0, 123456, tzinfo=UTC)
SOURCE = ChatSource(number=1, document_id=uuid4(), chunk_id=uuid4(), filename="cats.pdf", page=4)


@pytest.fixture
async def client(engine: AsyncEngine, sessions: Sessions) -> AsyncIterator[AsyncClient]:
    api = create_app()
    api.state.engine, api.state.session_factory = engine, sessions
    # Errors of the app become a 500 answer here, as they would for a browser.
    transport = ASGITransport(app=api, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


@pytest.fixture
async def alice(client: AsyncClient) -> Headers:
    return await login(client, "alice@example.com")


@pytest.fixture
async def bob(client: AsyncClient) -> Headers:
    return await login(client, "bob@example.com")


class Chats:
    def __init__(self, client: AsyncClient, sessions: Sessions) -> None:
        self.client = client
        self.sessions = sessions

    async def add(
        self, owner: Headers, title: str, *, minutes: int = 0, questions: int = 1
    ) -> ChatSession:
        me = await self.client.get("/api/v1/auth/me", headers=owner)
        chat = ChatSession(
            user_id=UUID(me.json()["id"]), title=title, updated_at=NOW + timedelta(minutes=minutes)
        )
        async with self.sessions() as session:
            session.add(chat)
            await session.flush()
            for number in range(questions):
                for role in MessageRole:
                    sources = [SOURCE.model_dump(mode="json")] if role == "assistant" else []
                    message = Message(
                        session_id=chat.id,
                        role=role,
                        content=f"{role} {number}",
                        sources=sources,
                        model="gpt-6-luna" if role == "assistant" else None,
                    )
                    session.add(message)
                    await session.flush()  # one by one, so that their order is certain
            await session.commit()
        return chat

    async def everything(self) -> list[tuple[Any, ...]]:
        async with self.sessions() as session:
            chats = await session.execute(select(ChatSession.__table__).order_by("id"))
            messages = await session.execute(select(Message.__table__).order_by("sequence"))
            return [tuple(row) for row in [*chats, *messages]]


@pytest.fixture
def chats(client: AsyncClient, sessions: Sessions) -> Chats:
    return Chats(client, sessions)


def problem(response: Response) -> tuple[int, str]:
    return response.status_code, response.json()["code"]


async def test_conversations_and_messages(
    client: AsyncClient, alice: Headers, chats: Chats
) -> None:
    chat = await chats.add(alice, "About cats")
    before = await chats.everything()

    listed = await client.get(URL, headers=alice)
    opened = await client.get(f"{URL}/{chat.id}", headers=alice)

    for response in (listed, opened):
        assert response.status_code == 200
        assert response.headers["cache-control"] == "private, no-store"
    summary = {
        "id": str(chat.id),
        "title": "About cats",
        "created_at": chat.created_at.isoformat().replace("+00:00", "Z"),
        "updated_at": "2026-12-17T10:00:00.123456Z",
    }
    assert listed.json() == {"items": [summary], "next_cursor": None}
    body = opened.json()
    question, answer = body.pop("messages")
    assert body == {**summary, "next_cursor": None}
    # Exactly these fields: no sequence, which counts everybody's messages.
    assert set(answer) == {
        "id",
        "role",
        "content",
        "sources",
        "refused",
        "model",
        "steps",
        "report",
        "text_removed",
        "deleted_documents",
        "created_at",
    }
    assert (question["text_removed"], answer["text_removed"]) == (False, False)
    assert (question["report"], answer["report"]) == (False, False)
    assert (question["steps"], answer["steps"]) == (None, None)  # written without the agent
    assert (question["model"], answer["model"]) == (None, "gpt-6-luna")  # who wrote the answer
    assert (question["role"], question["content"], question["refused"]) == ("user", "user 0", False)
    assert (answer["role"], answer["content"]) == ("assistant", "assistant 0")
    # There is no such document. A source stays readable after its document is gone,
    # and the answer says which of its documents are gone.
    assert (answer["sources"], answer["refused"]) == ([SOURCE.model_dump(mode="json")], False)
    assert answer["deleted_documents"] == [str(SOURCE.document_id)]
    assert question["deleted_documents"] == []
    assert await chats.everything() == before


@pytest.mark.parametrize("missing", [{"type", "start_seconds", "end_seconds"}, {"end_seconds"}])
async def test_sources_from_before_images_and_videos_can_be_read(
    client: AsyncClient, alice: Headers, chats: Chats, sessions: Sessions, missing: set[str]
) -> None:
    chat = await chats.add(alice, "Old")
    complete = SOURCE.model_dump(mode="json")
    old = {name: value for name, value in complete.items() if name not in missing}
    async with sessions() as session:
        await session.execute(
            update(Message).where(Message.role == "assistant").values(sources=[old])
        )
        await session.commit()

    page = await client.get(f"{URL}/{chat.id}", headers=alice)

    assert page.json()["messages"][1]["sources"] == [complete]


async def test_answer_without_sources_is_a_refusal(
    client: AsyncClient, alice: Headers, chats: Chats, sessions: Sessions
) -> None:
    chat = await chats.add(alice, "Empty", questions=0)
    async with sessions() as session:
        session.add(Message(session_id=chat.id, role=MessageRole.ASSISTANT, content="No."))
        await session.commit()

    [answer] = (await client.get(f"{URL}/{chat.id}", headers=alice)).json()["messages"]

    assert answer["refused"] is True


# --- Who may read what ---


async def test_nobody_sees_the_conversations_of_others(
    client: AsyncClient, alice: Headers, bob: Headers, chats: Chats
) -> None:
    hers = await chats.add(alice, "Private")
    his = await chats.add(bob, "Mine")

    listed = await client.get(URL, headers=bob)
    foreign = await client.get(f"{URL}/{hers.id}", headers=bob)
    unknown = await client.get(f"{URL}/{uuid4()}", headers=bob)

    assert [item["id"] for item in listed.json()["items"]] == [str(his.id)]
    assert problem(foreign) == problem(unknown) == (404, "chat_not_found")
    assert foreign.json()["message"] == unknown.json()["message"]  # it does not say "exists"


async def test_cursor_of_somebody_else_opens_nothing(
    client: AsyncClient, alice: Headers, bob: Headers, chats: Chats
) -> None:
    for minutes in (30, 20, 10):
        hers = await chats.add(alice, f"Private {minutes}", minutes=minutes)
    his = await chats.add(bob, "Mine")
    cursor = (await client.get(URL, headers=alice, params={"limit": 1})).json()["next_cursor"]
    [message, _] = (await client.get(f"{URL}/{hers.id}", headers=alice)).json()["messages"]

    listed = await client.get(URL, headers=bob, params={"cursor": cursor})
    messages = await client.get(f"{URL}/{his.id}", headers=bob, params={"cursor": message["id"]})
    unknown = await client.get(f"{URL}/{his.id}", headers=bob, params={"cursor": str(uuid4())})

    assert [item["title"] for item in listed.json()["items"]] == ["Mine"]
    assert problem(messages) == problem(unknown) == (422, "invalid_cursor")


@pytest.mark.parametrize("path", ["", f"/{uuid4()}"])
async def test_login_is_needed(client: AsyncClient, path: str) -> None:
    assert problem(await client.get(URL + path)) == (401, "not_authenticated")


# --- Pages ---


async def read_titles(client: AsyncClient, headers: Headers, limit: int) -> list[list[str]]:
    """The titles of all pages."""
    pages = []
    params: dict[str, str | int] = {"limit": limit}
    while True:
        body = (await client.get(URL, headers=headers, params=params)).json()
        pages.append([item["title"] for item in body["items"]])
        if body["next_cursor"] is None:
            return pages
        params["cursor"] = body["next_cursor"]


async def test_pages_of_conversations(client: AsyncClient, alice: Headers, chats: Chats) -> None:
    assert await read_titles(client, alice, 2) == [[]]
    for minutes in (3, 1, 4, 2):
        await chats.add(alice, str(minutes), minutes=minutes)

    assert await read_titles(client, alice, 3) == [["4", "3", "2"], ["1"]]
    assert await read_titles(client, alice, 2) == [["4", "3"], ["2", "1"]]  # no empty last page


async def test_equal_times_lose_nothing(client: AsyncClient, alice: Headers, chats: Chats) -> None:
    for number in range(5):
        await chats.add(alice, str(number))

    pages = await read_titles(client, alice, 2)

    assert [len(page) for page in pages] == [2, 2, 1]
    assert sorted(sum(pages, [])) == ["0", "1", "2", "3", "4"]


async def test_activity_between_two_pages_repeats_nothing(
    client: AsyncClient, alice: Headers, chats: Chats, sessions: Sessions
) -> None:
    added = {m: await chats.add(alice, str(m), minutes=m) for m in (1, 2, 3, 4)}
    first = (await client.get(URL, headers=alice, params={"limit": 2})).json()
    async with sessions() as session:  # the last one of the first page is used again
        chat = await session.get_one(ChatSession, added[3].id)
        chat.updated_at = NOW + timedelta(hours=1)
        await session.commit()

    params = {"limit": 2, "cursor": first["next_cursor"]}
    second = (await client.get(URL, headers=alice, params=params)).json()

    assert [item["title"] for item in first["items"]] == ["4", "3"]
    assert [item["title"] for item in second["items"]] == ["2", "1"]


async def test_pages_of_messages(client: AsyncClient, alice: Headers, chats: Chats) -> None:
    chat = await chats.add(alice, "Long", questions=3)
    await chats.add(alice, "Another one", questions=2)  # must not appear
    pages = []
    params: dict[str, str | int] = {"limit": 4}
    for _ in range(2):
        body = (await client.get(f"{URL}/{chat.id}", headers=alice, params=params)).json()
        pages.append([message["content"] for message in body["messages"]])
        params["cursor"] = body["next_cursor"]

    assert pages == [["user 1", "assistant 1", "user 2", "assistant 2"], ["user 0", "assistant 0"]]
    assert params["cursor"] is None


def encoded(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


@pytest.mark.parametrize(
    ("params", "code"),
    [
        ({"limit": "0"}, "validation_error"),
        ({"limit": "51"}, "validation_error"),
        ({"cursor": "a" * 201}, "validation_error"),
        ({"cursor": ""}, "invalid_cursor"),
        ({"cursor": "x"}, "invalid_cursor"),
        ({"cursor": "äöü"}, "invalid_cursor"),
        ({"cursor": encoded("no date|no id")}, "invalid_cursor"),
        ({"cursor": encoded(f"{NOW.isoformat()}|1")}, "invalid_cursor"),
        ({"cursor": encoded(f"2026-12-17T10:00:00|{uuid4()}")}, "invalid_cursor"),
        ({"cursor": encoded(f"0001-01-01T00:00:00+14:00|{uuid4()}")}, "invalid_cursor"),
    ],
)
async def test_bad_parameters(
    client: AsyncClient, alice: Headers, params: dict[str, str], code: str
) -> None:
    assert problem(await client.get(URL, headers=alice, params=params)) == (422, code)


@pytest.mark.parametrize("year", ["0001", "9999"])
async def test_extreme_dates_do_not_break_the_database(
    client: AsyncClient, alice: Headers, year: str
) -> None:
    cursor = encoded(f"{year}-01-01T00:00:00+00:00|{uuid4()}")

    assert (await client.get(URL, headers=alice, params={"cursor": cursor})).status_code == 200


@pytest.mark.parametrize("params", [{"limit": "0"}, {"limit": "101"}, {"cursor": "x"}])
async def test_bad_parameters_of_a_conversation(
    client: AsyncClient, alice: Headers, chats: Chats, params: dict[str, str]
) -> None:
    chat = await chats.add(alice, "Cats")

    response = await client.get(f"{URL}/{chat.id}", headers=alice, params=params)

    assert problem(response) == (422, "validation_error")


async def test_sources_and_steps_of_the_agent_can_be_read(
    client: AsyncClient, alice: Headers, chats: Chats
) -> None:
    chat = await chats.add(alice, "About cats")
    document_id = str(uuid4())
    sources = [
        SOURCE.model_dump(mode="json"),
        {
            "kind": "summary",
            "number": 2,
            "document_id": document_id,
            "filename": "a.pdf",
            "type": "pdf",
        },
        {"kind": "web", "number": 3, "url": "https://example.org/cats", "title": "Cats"},
    ]
    steps = [
        {"number": 1, "tool": "search_documents", "ok": True, "note": "Found 1.", "sources": [1]},
        {"number": 2, "tool": "unknown", "ok": False, "note": "Nothing was done.", "sources": []},
    ]
    async with chats.sessions() as session:
        await session.execute(
            update(Message).where(Message.role == "assistant").values(sources=sources, steps=steps)
        )
        await session.commit()

    page = await client.get(f"{URL}/{chat.id}", headers=alice)

    assert page.status_code == 200
    answer = page.json()["messages"][1]
    assert answer["sources"] == sources
    assert [source["kind"] for source in answer["sources"]] == ["passage", "summary", "web"]
    assert answer["steps"] == steps


async def test_sources_from_before_the_agent_are_passages(
    client: AsyncClient, alice: Headers, chats: Chats
) -> None:
    chat = await chats.add(alice, "About cats")
    old = SOURCE.model_dump(mode="json")
    del old["kind"]
    async with chats.sessions() as session:
        await session.execute(
            update(Message).where(Message.role == "assistant").values(sources=[old])
        )
        await session.commit()

    page = await client.get(f"{URL}/{chat.id}", headers=alice)

    assert page.json()["messages"][1]["sources"] == [old | {"kind": "passage"}]
    assert page.json()["messages"][1]["steps"] is None


@pytest.mark.parametrize(
    ("steps", "report"),
    [
        ([{"number": 1, "tool": "generate_report", "ok": True, "note": "x", "sources": [1]}], True),
        # A report that was refused wrote nothing: the content is a normal answer then.
        (
            [{"number": 1, "tool": "generate_report", "ok": False, "note": "x", "sources": []}],
            False,
        ),
        (
            [{"number": 1, "tool": "search_documents", "ok": True, "note": "x", "sources": [1]}],
            False,
        ),
        ([], False),
        (None, False),
    ],
)
async def test_message_is_a_report_only_if_its_report_step_worked(
    client: AsyncClient,
    alice: Headers,
    chats: Chats,
    steps: list[dict[str, Any]] | None,
    report: bool,
) -> None:
    chat = await chats.add(alice, "About cats")
    async with chats.sessions() as session:
        await session.execute(
            update(Message).where(Message.role == "assistant").values(steps=steps)
        )
        await session.commit()

    page = await client.get(f"{URL}/{chat.id}", headers=alice)

    question, answer = page.json()["messages"]
    assert (question["report"], answer["report"]) == (False, report)


async def test_message_keeps_the_note_that_text_was_removed(
    client: AsyncClient, alice: Headers, chats: Chats
) -> None:
    chat = await chats.add(alice, "About cats")
    async with chats.sessions() as session:
        await session.execute(
            update(Message).where(Message.role == "assistant").values(text_removed=True)
        )
        await session.commit()

    page = await client.get(f"{URL}/{chat.id}", headers=alice)

    question, answer = page.json()["messages"]
    assert (question["text_removed"], answer["text_removed"]) == (False, True)


async def test_answer_names_the_cited_documents_that_were_deleted_since(
    client: AsyncClient, alice: Headers, bob: Headers, chats: Chats, sessions: Sessions
) -> None:
    async def add_document(owner: Headers) -> str:
        me = await client.get("/api/v1/auth/me", headers=owner)
        document = make_row(UUID(me.json()["id"]), file_hash=uuid4().hex * 2)
        async with sessions() as session:
            session.add(document)
            await session.commit()
        return str(document.id)

    kept, gone, of_bob = [await add_document(owner) for owner in (alice, alice, bob)]
    chat = await chats.add(alice, "About three files")
    sources = [
        {**SOURCE.model_dump(mode="json"), "number": 1, "document_id": kept},
        {**SOURCE.model_dump(mode="json"), "number": 2, "document_id": gone},
        {
            "kind": "summary",
            "number": 3,
            "document_id": gone,
            "filename": "gone.pdf",
            "type": "pdf",
        },
        {"kind": "web", "number": 4, "url": "https://example.com/", "title": "Example"},
        # Nobody can write this through the app. If it were there, it is not her document.
        {**SOURCE.model_dump(mode="json"), "number": 5, "document_id": of_bob},
    ]
    async with sessions() as session:
        await session.execute(
            update(Message).where(Message.role == "assistant").values(sources=sources)
        )
        await session.commit()

    async def deleted() -> list[str]:
        page = await client.get(f"{URL}/{chat.id}", headers=alice)
        answer = page.json()["messages"][1]
        assert [source["number"] for source in answer["sources"]] == [1, 2, 3, 4, 5]  # all stay
        found: list[str] = answer["deleted_documents"]
        return found

    assert await deleted() == [of_bob]

    async with sessions() as session:
        await session.execute(delete(Document).where(Document.id == UUID(gone)))
        await session.commit()

    assert await deleted() == [gone, of_bob]  # each once, in the order of the sources
    # What is saved was not touched.
    async with sessions() as session:
        saved = await session.scalars(select(Message.sources).where(Message.role == "assistant"))
        assert saved.one() == sources
