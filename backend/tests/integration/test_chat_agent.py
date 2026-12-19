"""Questions to the agent with the real PostgreSQL. OpenAI, the search and the web are fakes."""

import asyncio
import json
from contextlib import aclosing
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import httpx2
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine

from app.api.dependencies import get_chat_service
from app.llm.base import LLMError
from app.llm.tracing import LLMTracer
from app.main import create_app
from app.models import (
    ChatSession,
    ContentType,
    Document,
    DocumentStatus,
    Message,
    MessageRole,
    UsageLog,
    User,
    UserRole,
)
from app.schemas.chat import AgentDone, ChatDone, ChatSource, ChatStep, ChatText, WebSource
from app.services.agent.document_tools import SearchDocuments
from app.services.agent.report_tool import GenerateReport
from app.services.agent.service import AgentService
from app.services.agent.tools import Tool, Toolbox
from app.services.agent.web_tool import SearchWeb
from app.services.chat import REFUSAL, ChatNotFoundError, ChatService
from app.services.chat_history import ChatHistoryService
from app.services.cost_guard import CostGuard
from app.services.llm import LLMService
from app.websearch.base import WebResult
from tests.agent_fakes import FakeRetrieval, FakeWebSearches, passage
from tests.integration.conftest import Sessions
from tests.integration.test_documents import login
from tests.llm_fakes import FakeOpenAI, StreamedAnswer, answer, error, tool_call_answer

pytestmark = pytest.mark.integration

QUESTION = "How long do cats sleep?"
CATS = passage("Cats sleep 15 hours.", page=4)
COST_OF_A_CALL = Decimal("0.00017")  # what the fake replies are billed as
FOUND = {
    "number": 1,
    "tool": "search_documents",
    "ok": True,
    "note": "Found 1 passages in your documents.",
    "sources": [1],
}


def says(text: str) -> httpx2.Response:
    message = {"role": "assistant", "content": text}
    return answer(choices=[{"index": 0, "finish_reason": "stop", "message": message}])


def searches(query: str = "cats sleep") -> httpx2.Response:
    return tool_call_answer(("search_documents", json.dumps({"query": query})))


class Setup:
    def __init__(self, sessions: Sessions) -> None:
        self.sessions = sessions
        self.retrieval = FakeRetrieval(CATS)
        self.web = FakeWebSearches(WebResult("Cats", "https://example.org/cats", "Cats sleep."))

    def service(
        self, openai: FakeOpenAI, *, web: bool = False, report: bool = False
    ) -> ChatService:
        tracer = LLMTracer(None, capture_content=False)
        llm = LLMService(openai.provider(), tracer, CostGuard(self.sessions, Decimal(1)))
        tools: list[Tool[Any]] = [SearchDocuments(self.retrieval)]
        if web:
            tools.append(SearchWeb(self.web))
        if report:
            tools.append(GenerateReport())
        agent = AgentService(self.sessions, llm, Toolbox(tools), max_cost=Decimal("0.01"))
        return ChatService(self.sessions, self.retrieval, llm, agent=agent, web_search=web)

    async def add_user(self, email: str) -> UUID:
        async with self.sessions() as session:
            user = User(email=email, password_hash="x", role=UserRole.USER)  # noqa: S106
            session.add(user)
            await session.commit()
        return user.id

    async def add_document(self, owner_id: UUID, filename: str) -> None:
        async with self.sessions() as session:
            session.add(
                Document(
                    owner_id=owner_id,
                    filename=filename,
                    type=ContentType.PDF,
                    size_bytes=10,
                    file_hash=uuid4().hex * 2,
                    storage_key=uuid4().hex,
                    status=DocumentStatus.READY,
                    claim_id=uuid4(),
                )
            )
            await session.commit()

    async def messages(self) -> list[Message]:
        async with self.sessions() as session:
            return list(await session.scalars(select(Message).order_by(Message.sequence)))

    async def chats(self) -> list[ChatSession]:
        async with self.sessions() as session:
            return list(await session.scalars(select(ChatSession)))

    async def usage(self) -> list[UsageLog]:
        async with self.sessions() as session:
            return list(await session.scalars(select(UsageLog).order_by(UsageLog.created_at)))


@pytest.fixture
def setup(sessions: Sessions) -> Setup:
    return Setup(sessions)


@pytest.fixture
async def user(setup: Setup) -> UUID:
    return await setup.add_user("a@example.com")


async def ask(
    service: ChatService,
    user: UUID,
    session_id: UUID | None = None,
    *,
    web: bool = False,
    shown: list[ChatStep | ChatText | AgentDone] | None = None,
) -> tuple[list[ChatStep], str, AgentDone]:
    """`shown` collects the events, for a test that does not get to the end."""
    events = service.answer_with_agent(user, QUESTION, session_id, web_search=web)
    seen = [] if shown is None else shown
    async with aclosing(events):
        async for event in events:
            seen.append(event)
    *steps, text, done = seen
    assert isinstance(text, ChatText)
    assert isinstance(done, AgentDone)
    assert all(isinstance(step, ChatStep) for step in steps)
    return [step for step in steps if isinstance(step, ChatStep)], text.text, done


async def test_answer_of_the_agent_is_saved_with_its_steps_and_sources(
    setup: Setup, user: UUID
) -> None:
    openai = FakeOpenAI(searches(), says("Cats sleep 15 hours [1]."))

    steps, text, done = await ask(setup.service(openai), user)

    assert [step.model_dump() for step in steps] == [FOUND]
    assert (text, done.refused, done.model) == ("Cats sleep 15 hours [1].", False, "gpt-6-luna")
    source = ChatSource(
        number=1,
        document_id=CATS.document_id,
        chunk_id=CATS.chunk_id,
        filename=CATS.filename,
        page=4,
    )
    assert done.sources == [source]

    [chat] = await setup.chats()
    question, saved = await setup.messages()
    assert (chat.user_id, chat.title, chat.id) == (user, QUESTION, done.session_id)
    assert (question.role, question.content) == (MessageRole.USER, QUESTION)
    assert (question.steps, question.model) == (None, None)  # only answers have steps
    assert (saved.id, saved.content, saved.model) == (done.message_id, text, "gpt-6-luna")
    assert saved.steps == [FOUND]
    assert saved.sources == [source.model_dump(mode="json")]
    assert saved.sources[0]["kind"] == "passage"

    # Both model calls belong to this answer, and the cost in "done" is their sum.
    usage = await setup.usage()
    assert [row.operation for row in usage] == ["agent", "agent"]
    assert len({row.request_id for row in usage}) == 1
    assert all(row.user_id == user for row in usage)
    assert (done.cost_usd, done.cost_is_estimate) == (2 * COST_OF_A_CALL, False)


async def test_history_returns_the_steps_and_none_for_everything_else(
    setup: Setup, user: UUID
) -> None:
    stream = StreamedAnswer("Cats sleep 15 hours [1].").response()
    service = setup.service(FakeOpenAI(searches(), says("Cats sleep 15 hours [1]."), stream))
    _, _, done = await ask(service, user)

    # The next question in the same conversation does not ask for the agent.
    async with aclosing(service.answer(user, "And dogs?", done.session_id)) as events:
        normal = [event async for event in events]

    assert isinstance(normal[-1], ChatDone)
    history = await ChatHistoryService(setup.sessions).get_session(user, done.session_id, 10, None)
    assert [message.role for message in history.messages] == ["user", "assistant"] * 2
    assert [message.steps for message in history.messages] == [
        None,
        [ChatStep.model_validate(FOUND)],
        None,
        None,  # an answer of the normal chat: not "no steps", but "no agent"
    ]
    assert [message.steps for message in await setup.messages()] == [None, [FOUND], None, None]
    assert history.messages[1].sources == history.messages[3].sources


async def test_normal_chat_of_a_service_with_an_agent_is_as_it_always_was(
    setup: Setup, user: UUID
) -> None:
    openai = FakeOpenAI(StreamedAnswer("Cats sleep ", "15 hours [1].").response())

    async with aclosing(setup.service(openai, web=True).answer(user, QUESTION, None)) as events:
        shown = [event async for event in events]

    *texts, done = shown
    assert all(isinstance(event, ChatText) for event in texts)  # no step among them
    assert len(texts) > 1  # still streamed in pieces
    assert isinstance(done, ChatDone)
    [request] = openai.requests
    assert "tools" not in request  # the model was offered no tool
    assert request["stream"] is True
    assert setup.web.queries == []
    assert [row.operation for row in await setup.usage()] == ["chat"]
    assert [message.steps for message in await setup.messages()] == [None, None]


async def test_agent_that_needs_no_tool_has_an_empty_list_of_steps(
    setup: Setup, user: UUID
) -> None:
    steps, text, done = await ask(setup.service(FakeOpenAI(says("NO_ANSWER"))), user)

    assert (steps, text, done.refused, done.sources) == ([], REFUSAL, True, [])
    _, saved = await setup.messages()
    assert (saved.content, saved.sources, saved.steps) == (REFUSAL, [], [])
    history = await ChatHistoryService(setup.sessions).get_session(user, done.session_id, 10, None)
    assert (history.messages[1].refused, history.messages[1].steps) == (True, [])


async def test_web_source_is_saved_and_read_again(setup: Setup, user: UUID) -> None:
    web_call = tool_call_answer(("web_search", '{"query": "cats sleep"}'))
    openai = FakeOpenAI(web_call, says("Cats sleep a lot [1]."))

    steps, _, done = await ask(setup.service(openai, web=True), user, web=True)

    source = WebSource(kind="web", number=1, url="https://example.org/cats", title="Cats")
    assert done.sources == [source]
    assert [(step.tool, step.note) for step in steps] == [
        ("web_search", "Searched the web. Read 1 results.")
    ]
    assert setup.web.queries == [(user, "cats sleep")]
    _, saved = await setup.messages()
    assert saved.sources == [source.model_dump(mode="json")]
    history = await ChatHistoryService(setup.sessions).get_session(user, done.session_id, 10, None)
    assert history.messages[1].sources == [source]


async def test_web_is_not_searched_unless_this_question_allows_it(setup: Setup, user: UUID) -> None:
    web_call = tool_call_answer(("web_search", '{"query": "cats sleep"}'))
    openai = FakeOpenAI(web_call, says("NO_ANSWER"))

    steps, _, _ = await ask(setup.service(openai, web=True), user, web=False)

    assert setup.web.queries == []
    offered = [tool["function"]["name"] for tool in openai.requests[0]["tools"]]
    assert offered == ["search_documents"]  # the model was not even told about it
    assert [(step.tool, step.ok) for step in steps] == [("web_search", False)]


async def test_agent_works_with_the_documents_of_the_user_who_asks_and_no_others(
    setup: Setup, user: UUID
) -> None:
    other = await setup.add_user("b@example.com")
    await setup.add_document(user, "mine.pdf")
    await setup.add_document(other, "secret-of-somebody-else.pdf")
    openai = FakeOpenAI(searches(), says("Cats sleep 15 hours [1]."))

    await ask(setup.service(openai), user)

    listed = json.loads(openai.requests[0]["messages"][1]["content"])["documents"]
    assert listed == [{"name": "D1", "file": "mine.pdf", "type": "pdf"}]
    assert "secret" not in json.dumps(openai.requests)
    assert setup.retrieval.searches == [(user, "cats sleep")]
    assert {row.user_id for row in await setup.usage()} == {user}
    assert {chat.user_id for chat in await setup.chats()} == {user}


async def test_conversation_of_somebody_else_is_refused_before_anything_is_paid(
    setup: Setup, user: UUID
) -> None:
    other = await setup.add_user("b@example.com")
    openai = FakeOpenAI(says("NO_ANSWER"), says("never sent"))
    _, _, done = await ask(setup.service(openai), other)

    for session_id in (done.session_id, uuid4()):
        with pytest.raises(ChatNotFoundError):
            await ask(setup.service(openai), user, session_id)

    assert len(openai.requests) == 1  # only the question of the owner
    assert len(await setup.messages()) == 2
    assert {row.user_id for row in await setup.usage()} == {other}


async def test_run_that_fails_after_a_step_saves_nothing_but_is_charged(
    setup: Setup, user: UUID
) -> None:
    openai = FakeOpenAI(searches(), error(500), error(500), says("never sent"))
    shown: list[ChatStep | ChatText | AgentDone] = []

    with pytest.raises(LLMError):
        await ask(setup.service(openai), user, shown=shown)

    assert [event.model_dump() for event in shown] == [FOUND]  # the user saw the step
    assert await setup.chats() == []
    assert await setup.messages() == []
    assert len(openai.requests) == 3  # two attempts of the second call, and no third
    usage = await setup.usage()
    assert [row.operation for row in usage] == ["agent", "agent"]
    assert sum(row.cost_usd for row in usage) > COST_OF_A_CALL


async def test_user_who_leaves_during_a_run_saves_nothing_and_stops_the_calls(
    setup: Setup, user: UUID
) -> None:
    openai = FakeOpenAI()

    def then_hang() -> httpx2.Response:
        openai.may_answer.clear()
        return searches()

    openai._replies[:] = [then_hang, says("never sent"), says("never sent")]
    task = asyncio.create_task(ask(setup.service(openai), user))
    for _ in range(2):
        await openai.arrived.acquire()
    reserved = (await setup.usage())[-1]

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    openai.may_answer.set()
    await asyncio.sleep(0.1)

    assert len(openai.requests) == 2  # nothing was sent again
    assert await setup.chats() == []
    usage = await setup.usage()
    assert len(usage) == 2
    # The call that was under way keeps its whole reservation: OpenAI may still bill it.
    assert (usage[-1].cost_usd, usage[-1].is_estimate) == (reserved.cost_usd, True)


async def test_agent_through_the_api_with_a_login(
    engine: AsyncEngine, sessions: Sessions, setup: Setup
) -> None:
    openai = FakeOpenAI(searches(), says("Cats sleep 15 hours [1]."), says("never sent"))
    api = create_app()
    api.state.engine, api.state.session_factory = engine, sessions
    api.dependency_overrides[get_chat_service] = lambda: setup.service(openai)
    async with AsyncClient(transport=ASGITransport(app=api), base_url="http://test") as client:
        alice = await login(client, "alice@example.com")
        bob = await login(client, "bob@example.com")
        body = {"question": QUESTION, "agent": True}

        without_login = await client.post("/api/v1/chat", json=body)
        asked = await client.post("/api/v1/chat", json=body, headers=alice)
        names = [line[7:] for line in asked.text.splitlines() if line.startswith("event: ")]
        done = json.loads(asked.text.rsplit("data: ", 1)[1])
        chat_url = f"/api/v1/chat/sessions/{done['session_id']}"
        mine = await client.get(chat_url, headers=alice)
        theirs = await client.get(chat_url, headers=bob)
        local = await client.post("/api/v1/chat", json=body | {"model": "local"}, headers=alice)
        web = await client.post("/api/v1/chat", json=body | {"web_search": True}, headers=alice)
        info = await client.get("/api/v1/chat/agent", headers=alice)

    assert without_login.status_code == 401
    assert (asked.status_code, names) == (200, ["step", "text", "done"])
    assert mine.json()["messages"][1]["steps"] == [FOUND]
    assert mine.json()["messages"][0]["steps"] is None
    assert theirs.status_code == 404
    # Refused, and neither answered by another model nor without the web.
    assert (local.status_code, local.json()["code"]) == (409, "agent_model_not_supported")
    assert (web.status_code, web.json()["code"]) == (409, "web_search_not_available")
    assert info.json() == {"available": True, "web_search": False, "model": "gpt-6-luna"}
    assert len(openai.requests) == 2
    assert len(await setup.messages()) == 2


# --- Reports (step 8.1e)


def reports(*findings: str) -> httpx2.Response:
    return tool_call_answer(("generate_report", json.dumps({"findings": list(findings)})))


async def test_report_is_saved_as_the_answer_and_marked_in_the_history(
    setup: Setup, user: UUID
) -> None:
    openai = FakeOpenAI(searches(), reports("Cats sleep 15 hours [1]."), says("never sent"))

    steps, text, done = await ask(setup.service(openai, report=True), user)

    assert [(step.tool, step.ok) for step in steps] == [
        ("search_documents", True),
        ("generate_report", True),
    ]
    assert (done.report, done.refused, done.model) == (True, False, "gpt-6-luna")
    assert text.startswith(f"# Report\n\n**Question:** {QUESTION}\n\n## Findings\n\n")
    assert "- Cats sleep 15 hours. [1]" in text
    assert f"- [1] {CATS.filename}, page 4" in text
    assert [source.number for source in done.sources] == [1]
    assert len(openai.requests) == 2  # writing the report was no model call of its own

    _, saved = await setup.messages()
    assert saved.content == text
    assert [step["tool"] for step in saved.steps or []] == ["search_documents", "generate_report"]
    history = await ChatHistoryService(setup.sessions).get_session(user, done.session_id, 10, None)
    assert [message.report for message in history.messages] == [False, True]
    assert history.messages[1].content == text
    # Both model calls, and nothing else, were paid for this answer.
    assert done.cost_usd == 2 * COST_OF_A_CALL
    assert [row.operation for row in await setup.usage()] == ["agent", "agent"]


async def test_report_cites_only_what_the_user_who_asks_has_read_in_this_run(
    setup: Setup, user: UUID
) -> None:
    other = await setup.add_user("b@example.com")
    first = FakeOpenAI(searches(), reports("Cats sleep 15 hours [1]."))
    await ask(setup.service(first, report=True), other)
    # The second user reads nothing, and names the number that the first user's run had.
    setup.retrieval.passages = []
    second = FakeOpenAI(searches(), reports("Cats sleep 15 hours [1]."), says("NO_ANSWER"))

    steps, text, done = await ask(setup.service(second, report=True), user)

    assert [(step.tool, step.ok) for step in steps] == [
        ("search_documents", True),
        ("generate_report", False),
    ]
    assert (text, done.report, done.refused, done.sources) == (REFUSAL, False, True, [])
    assert CATS.filename not in json.dumps(second.requests)
    assert {message.session_id for message in await setup.messages()} == {
        chat.id for chat in await setup.chats()
    }


async def test_report_through_the_api_is_text_in_an_event_and_the_history_marks_it(
    engine: AsyncEngine, sessions: Sessions, setup: Setup
) -> None:
    hostile = reports("Cats <script>alert(1)</script> ![x](https://evil.example/p) sleep [1].")
    openai = FakeOpenAI(searches(), hostile)
    api = create_app()
    api.state.engine, api.state.session_factory = engine, sessions
    api.dependency_overrides[get_chat_service] = lambda: setup.service(openai, report=True)
    async with AsyncClient(transport=ASGITransport(app=api), base_url="http://test") as client:
        alice = await login(client, "alice@example.com")
        bob = await login(client, "bob@example.com")
        body = {"question": QUESTION, "agent": True}

        asked = await client.post("/api/v1/chat", json=body, headers=alice)
        done = json.loads(asked.text.rsplit("data: ", 1)[1])
        chat_url = f"/api/v1/chat/sessions/{done['session_id']}"
        mine = await client.get(chat_url, headers=alice)
        theirs = await client.get(chat_url, headers=bob)

    assert asked.headers["content-type"] == "text/event-stream; charset=utf-8"
    assert done["report"] is True
    answer = mine.json()["messages"][1]
    assert answer["report"] is True
    assert mine.headers["content-type"] == "application/json"
    assert mine.headers["cache-control"] == "private, no-store"
    # What was saved is already safe to show as Markdown.
    assert "evil.example" not in answer["content"]
    assert "<script>" not in answer["content"]
    assert r"\<script\>" in answer["content"]
    assert theirs.status_code == 404


async def test_agent_answer_that_lost_its_end_says_so_now_and_in_the_history(
    setup: Setup, user: UUID
) -> None:
    openai = FakeOpenAI(searches(), says("Cats sleep 15 hours [1]. Dogs never sleep."))

    _, text, done = await ask(setup.service(openai), user)

    assert (text, done.text_removed, done.refused) == ("Cats sleep 15 hours [1]", True, False)
    _, saved = await setup.messages()
    assert (saved.content, saved.text_removed) == (text, True)
    history = await ChatHistoryService(setup.sessions).get_session(user, done.session_id, 10, None)
    assert [message.text_removed for message in history.messages] == [False, True]


async def test_report_and_whole_answer_have_nothing_removed(setup: Setup, user: UUID) -> None:
    # A report leaves statements without a source out as well. It says so in its own text.
    report = FakeOpenAI(searches(), reports("Cats sleep 15 hours [1].", "Dogs never sleep."))
    whole = FakeOpenAI(searches(), says("Cats sleep 15 hours [1]."))

    _, text, first = await ask(setup.service(report, report=True), user)
    _, _, second = await ask(setup.service(whole), user)

    assert (first.report, first.text_removed) == (True, False)
    assert "1 statements were left out" in text
    assert second.text_removed is False
