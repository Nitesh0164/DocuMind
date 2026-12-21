"""Tests for the chat route and its event stream. The service behind it is a fake."""

import asyncio
import json
from collections.abc import AsyncGenerator, AsyncIterator, Callable
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient, Response
from starlette.types import Message

from app.api.dependencies import get_chat_login, get_chat_service, get_current_user
from app.api.event_stream import EventStream
from app.core.exceptions import AppError
from app.llm.base import LLMError, LLMUnavailableError
from app.main import create_app
from app.models import User, UserRole
from app.schemas.chat import (
    AgentDone,
    ChatAgentResponse,
    ChatDone,
    ChatModel,
    ChatSource,
    ChatStep,
    ChatText,
    ModelChoice,
    SummarySource,
    WebSource,
)
from app.services.agent.service import AgentBudgetError, AgentTimeoutError
from app.services.auth import Login
from app.services.chat import (
    AgentModelError,
    AgentNotAvailableError,
    ChatNotFoundError,
    ModelNotAvailableError,
    WebSearchNotAvailableError,
)
from app.services.cost_guard import DailyLimitError
from app.services.retrieval import SearchUnavailableError

URL = "/api/v1/chat"
USER_ID, SESSION_ID = uuid4(), uuid4()
DONE = ChatDone(
    session_id=SESSION_ID,
    message_id=uuid4(),
    refused=False,
    sources=[],
    cost_usd=Decimal("0.00000031"),
    cost_is_estimate=True,
    model="gpt-6-luna",
)
Step = ChatText | ChatDone | ChatStep | AgentDone | Exception | asyncio.Event


class FakeService:
    """Yields the prepared events. An exception is raised, and an Event waits forever."""

    def __init__(self) -> None:
        self.steps: list[Step] = [ChatText(text="Hello\n\nthere"), DONE]
        self.questions: list[tuple[UUID, str, UUID | None]] = []
        self.models_asked: list[ModelChoice] = []
        self.roles: list[UserRole | None] = []
        self.offered = [ChatModel(id="default", name="gpt-6-luna", local=False)]
        self.closed = False
        # What reached answer_with_agent(): the user, the question, the model, the web.
        self.agent_runs: list[tuple[UUID, str, UUID | None, ModelChoice, bool]] = []
        self.agent = ChatAgentResponse(available=False, web_search=False, model=None)
        # The login of a demo account that reached the service with each question.
        self.visitors: list[UUID | None] = []

    def agent_info(self) -> ChatAgentResponse:
        return self.agent

    async def answer_with_agent(
        self,
        user_id: UUID,
        question: str,
        session_id: UUID | None,
        model: ModelChoice = "default",
        *,
        web_search: bool = False,
        visitor_id: UUID | None = None,
    ) -> AsyncGenerator[ChatStep | ChatText | AgentDone]:
        self.agent_runs.append((user_id, question, session_id, model, web_search))
        self.visitors.append(visitor_id)
        async for step in self._play():
            assert not isinstance(step, ChatDone)
            yield step

    def models(self, role: UserRole | None = None) -> list[ChatModel]:
        self.roles.append(role)
        return self.offered

    async def answer(
        self,
        user_id: UUID,
        question: str,
        session_id: UUID | None,
        model: ModelChoice = "default",
        role: UserRole | None = None,
        *,
        visitor_id: UUID | None = None,
    ) -> AsyncGenerator[ChatText | ChatDone]:
        self.questions.append((user_id, question, session_id))
        self.visitors.append(visitor_id)
        self.models_asked.append(model)
        self.roles.append(role)
        async for step in self._play():
            assert isinstance(step, ChatText | ChatDone)
            yield step

    async def _play(self) -> AsyncGenerator[ChatText | ChatDone | ChatStep | AgentDone]:
        try:
            for step in self.steps:
                if isinstance(step, Exception):
                    raise step
                if isinstance(step, asyncio.Event):
                    step.set()
                    await asyncio.Event().wait()
                else:
                    yield step
        finally:
            await asyncio.sleep(0)  # a clean-up that needs time, such as settling the cost
            self.closed = True


@pytest.fixture
def service() -> FakeService:
    return FakeService()


@pytest.fixture
def app(service: FakeService) -> FastAPI:
    app = create_app()
    app.dependency_overrides[get_chat_service] = lambda: service
    app.dependency_overrides[get_chat_login] = lambda: Login(User(id=USER_ID))
    return app


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client


def events(response: Response) -> list[tuple[str, dict[str, Any]]]:
    result = []
    for block in response.text.removesuffix("\n\n").split("\n\n"):
        name, data = block.split("\n")
        result.append((name.removeprefix("event: "), json.loads(data.removeprefix("data: "))))
    return result


async def test_events_arrive(client: AsyncClient, service: FakeService) -> None:
    body = {"question": "  Why?  ", "session_id": str(SESSION_ID)}
    response = await client.post(URL, json=body)

    assert response.status_code == 200
    assert response.headers["content-type"] == "text/event-stream; charset=utf-8"
    assert response.headers["cache-control"] == "no-store"
    assert "content-length" not in response.headers
    assert events(response) == [
        ("text", {"text": "Hello\n\nthere"}),
        (
            "done",
            {
                "session_id": str(SESSION_ID),
                "message_id": str(DONE.message_id),
                "refused": False,
                "sources": [],
                "cost_usd": "0.00000031",  # and not "3.1E-7"
                "cost_is_estimate": True,
                "model": "gpt-6-luna",
                "text_removed": False,
                "cached": False,
            },
        ),
    ]
    assert service.questions == [(USER_ID, "Why?", SESSION_ID)]
    assert service.models_asked == ["default"]  # nobody gets the local model without asking


async def test_the_chosen_model_reaches_the_service(
    client: AsyncClient, service: FakeService
) -> None:
    await client.post(URL, json={"question": "Why?", "model": "local"})

    assert service.models_asked == ["local"]


async def test_models_are_listed(app: FastAPI, client: AsyncClient, service: FakeService) -> None:
    app.dependency_overrides[get_current_user] = lambda: User(id=USER_ID)
    service.offered.append(
        ChatModel(id="local", name="documind-test", local=True, experimental=True)
    )

    response = await client.get(f"{URL}/models")

    assert response.status_code == 200
    assert response.json() == {
        "items": [
            {"id": "default", "name": "gpt-6-luna", "local": False, "experimental": False},
            {"id": "local", "name": "documind-test", "local": True, "experimental": True},
        ]
    }


@pytest.mark.parametrize("role", [UserRole.USER, UserRole.ADMIN])
async def test_the_role_of_the_user_reaches_the_service(
    app: FastAPI, client: AsyncClient, service: FakeService, role: UserRole
) -> None:
    """The service decides with it who may use an experimental model. The route does not."""
    app.dependency_overrides[get_chat_login] = lambda: Login(User(id=USER_ID, role=role))
    app.dependency_overrides[get_current_user] = lambda: User(id=USER_ID, role=role)

    await client.post(URL, json={"question": "Why?", "model": "local"})
    await client.get(f"{URL}/models")

    assert service.roles == [role, role]


async def test_models_need_a_login(app: FastAPI, client: AsyncClient) -> None:
    async with app.router.lifespan_context(app):
        response = await client.get(f"{URL}/models")

    assert response.status_code == 401


@pytest.mark.parametrize(
    ("problem", "status", "code"),
    [
        (ChatNotFoundError(), 404, "chat_not_found"),
        (ModelNotAvailableError(), 409, "model_not_available"),
        (DailyLimitError(), 429, "daily_limit_reached"),
        (LLMError("x", uncertain_attempts=0), 502, "llm_error"),
        (LLMUnavailableError("x", uncertain_attempts=3), 503, "llm_unavailable"),
        (SearchUnavailableError(), 503, "search_unavailable"),
        (RuntimeError("private"), 500, "internal_error"),
    ],
)
async def test_problem_before_the_first_event_is_a_normal_error(
    client: AsyncClient, service: FakeService, problem: Exception, status: int, code: str
) -> None:
    service.steps = [problem]

    response = await client.post(URL, json={"question": "Why?"})

    assert response.status_code == status
    assert response.headers["content-type"] == "application/json"
    assert response.json()["code"] == code
    assert response.json()["request_id"] == response.headers["x-request-id"]
    assert "private" not in response.text
    assert ("retry-after" in response.headers) == (status == 429)


@pytest.mark.parametrize(
    ("problem", "code"),
    [
        (LLMUnavailableError("Stopped", uncertain_attempts=1), "llm_unavailable"),
        (RuntimeError("private"), "internal_error"),
    ],
)
async def test_problem_after_the_first_event_is_an_event(
    client: AsyncClient, service: FakeService, problem: Exception, code: str
) -> None:
    service.steps = [ChatText(text="Half"), problem]

    response = await client.post(URL, json={"question": "Why?"})

    assert response.status_code == 200
    (first, _), (second, data) = events(response)
    assert (first, second) == ("text", "error")
    assert data["code"] == code
    assert data["request_id"] == response.headers["x-request-id"]
    assert "private" not in response.text


@pytest.mark.parametrize(
    "body",
    [
        b"{}",
        b'{"question": "   "}',
        b'{"question": "a\\u0000b"}',
        b'{"question": "\\ud800"}',
        b'{"question": "Why?", "session_id": "1"}',
        b'{"question": "Why?", "owner_id": "1"}',
        b'{"question": "Why?", "model": "gpt-9"}',  # only the names we offer
        b'{"question": "Why?", "model": null}',
        json.dumps({"question": "x" * 2001}).encode(),
    ],
)
async def test_invalid_request(client: AsyncClient, service: FakeService, body: bytes) -> None:
    response = await client.post(URL, content=body, headers={"content-type": "application/json"})

    assert response.status_code == 422
    assert response.json()["code"] == "validation_error"
    assert service.questions == []


async def test_login_is_needed(app: FastAPI, client: AsyncClient, service: FakeService) -> None:
    del app.dependency_overrides[get_chat_login]
    async with app.router.lifespan_context(app):
        response = await client.post(URL, json={"question": "Why?"})

    assert response.status_code == 401
    assert service.questions == []


async def ask_and_leave(
    app: FastAPI, waiting: asyncio.Event, question: dict[str, Any] | None = None
) -> list[Message]:
    """Send a question, and close the connection once the service waits."""
    body = json.dumps(question or {"question": "Why?"}).encode()
    sent: list[Message] = []
    requests: list[Message] = [{"type": "http.request", "body": body, "more_body": False}]

    async def receive() -> Message:
        if requests:
            return requests.pop()
        await waiting.wait()
        return {"type": "http.disconnect"}

    async def send(message: Message) -> None:
        sent.append(message)

    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": "POST",
        "path": URL,
        "raw_path": URL.encode(),
        "root_path": "",
        "scheme": "http",
        "query_string": b"",
        "headers": [(b"content-type", b"application/json")],
        "client": ("test", 1),
        "server": ("test", 80),
    }
    async with asyncio.timeout(5):
        await app(scope, receive, send)
    return sent


@pytest.mark.parametrize(
    ("before", "messages"),
    [
        pytest.param(lambda: [], 0, id="before the first text"),
        pytest.param(lambda: [ChatText(text="Half")], 2, id="during the answer"),
    ],
)
async def test_leaving_stops_the_service(
    app: FastAPI, service: FakeService, before: Callable[[], list[Step]], messages: int
) -> None:
    waiting = asyncio.Event()
    service.steps = [*before(), waiting, DONE]

    sent = await ask_and_leave(app, waiting)

    assert service.closed  # already when the request ends, so nothing runs on unnoticed
    assert len(sent) == messages


async def test_failed_connection_closes_the_service(service: FakeService) -> None:
    """The service is between two events when sending fails."""
    service.steps = [ChatText(text="One"), ChatText(text="Two"), AppError("never reached")]
    stream = service.answer(USER_ID, "Why?", None)

    async def receive() -> Message:
        await asyncio.Event().wait()
        raise AssertionError

    async def send(message: Message) -> None:
        raise OSError

    with pytest.raises(OSError):  # noqa: PT011
        await EventStream(stream, {ChatText: "text"})({"type": "http"}, receive, send)

    assert service.closed


# --- The agent (step 8.1d)

AGENT_STEP = ChatStep(
    number=1,
    tool="search_documents",
    ok=True,
    note="Found 2 passages in your documents.",
    sources=[1, 2],
)
DOCUMENT_ID, CHUNK_ID = uuid4(), uuid4()
AGENT_DONE = AgentDone(
    session_id=SESSION_ID,
    message_id=uuid4(),
    refused=False,
    sources=[
        ChatSource(
            number=1, document_id=DOCUMENT_ID, chunk_id=CHUNK_ID, filename="cats.pdf", page=4
        ),
        SummarySource(
            kind="summary", number=2, document_id=DOCUMENT_ID, filename="cats.pdf", type="pdf"
        ),
        WebSource(kind="web", number=3, url="https://example.org/cats", title="Cats"),
    ],
    cost_usd=Decimal("0.0021"),
    model="gpt-6-luna",
)


async def test_agent_is_used_only_for_a_question_that_asks_for_it(
    client: AsyncClient, service: FakeService
) -> None:
    await client.post(URL, json={"question": "Why?"})
    await client.post(URL, json={"question": "Why?", "agent": False, "web_search": False})

    assert len(service.questions) == 2
    assert service.agent_runs == []


async def test_steps_of_the_agent_arrive_as_events(
    client: AsyncClient, service: FakeService
) -> None:
    service.steps = [AGENT_STEP, ChatText(text="Cats sleep [1][2][3]."), AGENT_DONE]
    body = {"question": " Why? ", "session_id": str(SESSION_ID), "agent": True}

    response = await client.post(URL, json=body)

    assert response.status_code == 200
    step, text, done = events(response)
    assert step == (
        "step",
        {
            "number": 1,
            "tool": "search_documents",
            "ok": True,
            "note": "Found 2 passages in your documents.",
            "sources": [1, 2],
        },
    )
    assert text == ("text", {"text": "Cats sleep [1][2][3]."})
    assert done[0] == "done"
    assert done[1]["cost_usd"] == "0.0021"
    assert done[1]["report"] is False
    assert done[1]["text_removed"] is False
    assert done[1]["sources"] == [
        {
            "kind": "passage",
            "number": 1,
            "document_id": str(DOCUMENT_ID),
            "chunk_id": str(CHUNK_ID),
            "filename": "cats.pdf",
            "type": "pdf",
            "page": 4,
            "start_seconds": None,
            "end_seconds": None,
        },
        {
            "kind": "summary",
            "number": 2,
            "document_id": str(DOCUMENT_ID),
            "filename": "cats.pdf",
            "type": "pdf",
        },
        {"kind": "web", "number": 3, "url": "https://example.org/cats", "title": "Cats"},
    ]
    # The user is the one of the login. The web was not asked for, so it is not allowed.
    assert service.agent_runs == [(USER_ID, "Why?", SESSION_ID, "default", False)]
    assert service.questions == []  # and the normal chat was not asked as well


async def test_web_search_is_allowed_only_by_the_question_itself(
    client: AsyncClient, service: FakeService
) -> None:
    service.steps = [AGENT_DONE]

    await client.post(URL, json={"question": "Why?", "agent": True, "web_search": True})
    await client.post(URL, json={"question": "And then?", "agent": True})

    assert [run[4] for run in service.agent_runs] == [True, False]  # not remembered


async def test_model_that_was_chosen_with_the_agent_reaches_the_service_unchanged(
    client: AsyncClient, service: FakeService
) -> None:
    """The service refuses it. The route must not turn it into the default on the way."""
    service.steps = [AgentModelError()]

    response = await client.post(URL, json={"question": "Why?", "agent": True, "model": "local"})

    assert (response.status_code, response.json()["code"]) == (409, "agent_model_not_supported")
    assert [run[3] for run in service.agent_runs] == ["local"]
    assert service.questions == []


@pytest.mark.parametrize(
    "body",
    [
        # Only the JSON value true switches something on.
        {"question": "Why?", "agent": "true"},
        {"question": "Why?", "agent": 1},
        {"question": "Why?", "agent": "yes"},
        {"question": "Why?", "agent": None},
        {"question": "Why?", "agent": True, "web_search": "true"},
        {"question": "Why?", "agent": True, "web_search": 1},
        # The web search is a tool of the agent.
        {"question": "Why?", "web_search": True},
        {"question": "Why?", "agent": False, "web_search": True},
        # The model cannot be given tools, limits or a user by the client.
        {"question": "Why?", "agent": True, "tools": ["web_search"]},
        {"question": "Why?", "agent": True, "max_steps": 50},
        {"question": "Why?", "agent": True, "user_id": str(uuid4())},
    ],
)
async def test_invalid_agent_request(
    client: AsyncClient, service: FakeService, body: dict[str, Any]
) -> None:
    response = await client.post(URL, json=body)

    assert (response.status_code, response.json()["code"]) == (422, "validation_error")
    assert service.agent_runs == []
    assert service.questions == []  # and no answer without the agent in its place


@pytest.mark.parametrize(
    ("problem", "status", "code"),
    [
        (AgentNotAvailableError(), 409, "agent_not_available"),
        (WebSearchNotAvailableError(), 409, "web_search_not_available"),
        (AgentBudgetError(), 429, "agent_budget_too_low"),
        (AgentTimeoutError(), 504, "agent_timeout"),
        (ChatNotFoundError(), 404, "chat_not_found"),
    ],
)
async def test_agent_that_cannot_start_is_a_normal_error_and_nothing_answers_instead(
    client: AsyncClient, service: FakeService, problem: Exception, status: int, code: str
) -> None:
    service.steps = [problem]

    response = await client.post(URL, json={"question": "Why?", "agent": True})

    assert (response.status_code, response.json()["code"]) == (status, code)
    assert ("retry-after" in response.headers) == (status == 429)
    assert service.questions == []


async def test_agent_that_fails_after_a_step_sends_an_error_event(
    client: AsyncClient, service: FakeService
) -> None:
    service.steps = [AGENT_STEP, AgentTimeoutError()]

    response = await client.post(URL, json={"question": "Why?", "agent": True})

    assert response.status_code == 200
    (first, _), (second, data) = events(response)
    assert (first, second, data["code"]) == ("step", "error", "agent_timeout")
    assert service.questions == []


async def test_agent_needs_a_login(app: FastAPI, client: AsyncClient, service: FakeService) -> None:
    del app.dependency_overrides[get_chat_login]
    async with app.router.lifespan_context(app):
        asked = await client.post(URL, json={"question": "Why?", "agent": True})
        info = await client.get(f"{URL}/agent")

    assert (asked.status_code, info.status_code) == (401, 401)
    assert service.agent_runs == []


async def test_what_the_agent_can_do_is_told(
    app: FastAPI, client: AsyncClient, service: FakeService
) -> None:
    app.dependency_overrides[get_current_user] = lambda: User(id=USER_ID, role=UserRole.USER)

    off = await client.get(f"{URL}/agent")
    service.agent = ChatAgentResponse(available=True, web_search=True, model="gpt-6-luna")
    on = await client.get(f"{URL}/agent")

    assert off.json() == {"available": False, "web_search": False, "model": None}
    assert on.json() == {"available": True, "web_search": True, "model": "gpt-6-luna"}


async def test_leaving_stops_the_agent(app: FastAPI, service: FakeService) -> None:
    waiting = asyncio.Event()
    service.steps = [AGENT_STEP, waiting]

    sent = await ask_and_leave(app, waiting, {"question": "Why?", "agent": True})

    assert [message["type"] for message in sent] == ["http.response.start", "http.response.body"]
    assert b"event: step" in sent[1]["body"]
    assert service.closed


async def test_done_says_if_the_answer_is_a_report(
    client: AsyncClient, service: FakeService
) -> None:
    report = "# Report\n\n## Findings\n\n- Cats sleep. [1]\n"
    service.steps = [ChatText(text=report), AGENT_DONE.model_copy(update={"report": True})]

    response = await client.post(URL, json={"question": "A report, please", "agent": True})

    text, done = events(response)
    assert text == ("text", {"text": report})  # as text in JSON, never as a page
    assert done[1]["report"] is True
    assert response.headers["content-type"] == "text/event-stream; charset=utf-8"


async def test_done_says_if_text_without_a_source_was_removed(
    client: AsyncClient, service: FakeService
) -> None:
    service.steps = [
        ChatText(text="Cats sleep [1]."),
        AGENT_DONE.model_copy(update={"text_removed": True}),
    ]

    response = await client.post(URL, json={"question": "Why?", "agent": True})

    _, done = events(response)
    assert done[1]["text_removed"] is True


# --- a demo account ---


@pytest.mark.parametrize("agent", [False, True])
async def test_login_of_a_demo_account_reaches_the_service_with_every_question(
    app: FastAPI, client: AsyncClient, service: FakeService, agent: bool
) -> None:
    """The service saves the conversation under it, apart from other logins."""
    visitor = uuid4()
    demo = User(id=USER_ID, role=UserRole.DEMO)
    app.dependency_overrides[get_chat_login] = lambda: Login(demo, visitor)
    service.agent = ChatAgentResponse(available=True, web_search=False, model="gpt-6-luna")

    await client.post(URL, json={"question": "Why?", "agent": agent})

    assert service.visitors == [visitor]


async def test_normal_account_sends_no_visitor(client: AsyncClient, service: FakeService) -> None:
    await client.post(URL, json={"question": "Why?"})

    assert service.visitors == [None]
