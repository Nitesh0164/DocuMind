"""Tests for the application factory."""

from collections.abc import AsyncIterator, Sequence
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr

from app.core.config import Settings
from app.llm.tracing import LLMTracer
from app.main import create_app
from app.models import UserRole
from app.services.agent.tools import Tool, Toolbox
from app.services.answer_cache import AnswerCache
from app.services.chat import ChatService


@pytest.fixture
async def client() -> AsyncIterator[AsyncClient]:
    """An HTTP client that calls the app in memory, without a real server."""
    transport = ASGITransport(app=create_app())
    async with AsyncClient(transport=transport, base_url="http://test") as http_client:
        yield http_client


async def test_openapi_schema_is_served_under_api_v1(client: AsyncClient) -> None:
    response = await client.get("/api/v1/openapi.json")

    assert response.status_code == 200
    assert response.json()["info"]["title"] == "DocuMind API"


async def test_docs_page_is_served_under_api_v1(client: AsyncClient) -> None:
    response = await client.get("/api/v1/docs")

    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]


async def test_default_unversioned_docs_are_disabled(client: AsyncClient) -> None:
    for path in ("/docs", "/redoc", "/openapi.json"):
        response = await client.get(path)
        assert response.status_code == 404, path


def test_factory_returns_independent_apps() -> None:
    assert create_app() is not create_app()


async def test_startup_creates_the_chat_service_and_shutdown_works() -> None:
    """No client connects at startup, so this needs neither Docker nor OpenAI."""
    app = create_app()

    async with app.router.lifespan_context(app):
        assert isinstance(app.state.chat_service, ChatService)


@pytest.mark.parametrize("enabled", [True, False])
async def test_chat_service_gets_the_answer_cache_only_if_it_is_switched_on(
    monkeypatch: pytest.MonkeyPatch, enabled: bool
) -> None:
    settings = Settings(_env_file=None, answer_cache_enabled=enabled, answer_cache_ttl_seconds=90)
    monkeypatch.setattr("app.main.get_settings", lambda: settings)
    app = create_app()

    async with app.router.lifespan_context(app):
        cache = app.state.chat_service._cache

    assert (cache is not None) is enabled
    if cache is not None:
        assert isinstance(cache, AnswerCache)
        assert cache._ttl_seconds == 90


@pytest.mark.parametrize(
    ("enabled", "experimental", "for_users", "for_admins"),
    [
        (False, False, [], []),
        # For developers: the gate is not passed, so only admins get it, and it is marked.
        (False, True, [], [("local", True)]),
        # The gate is passed: everybody gets it, and nothing is experimental about it.
        (True, False, [("local", False)], [("local", False)]),
        (True, True, [("local", False)], [("local", False)]),
    ],
)
async def test_switches_decide_who_is_offered_the_local_model(
    monkeypatch: pytest.MonkeyPatch,
    enabled: bool,
    experimental: bool,
    for_users: list[tuple[str, bool]],
    for_admins: list[tuple[str, bool]],
) -> None:
    settings = Settings(
        _env_file=None, local_model_enabled=enabled, local_model_experimental=experimental
    )
    monkeypatch.setattr("app.main.get_settings", lambda: settings)
    app = create_app()

    async with app.router.lifespan_context(app):
        service: ChatService = app.state.chat_service
        offered = {
            role: [(model.id, model.experimental) for model in service.models(role)]
            for role in UserRole
        }

    default = ("default", False)  # always there, always the first
    assert offered == {
        UserRole.USER: [default, *for_users],
        UserRole.ADMIN: [default, *for_admins],
        # A demo account gets what every user gets, and never an experimental model.
        UserRole.DEMO: [default, *for_users],
    }


# --- The agent (step 8.1d)


async def read_agent(
    monkeypatch: pytest.MonkeyPatch, settings: Settings
) -> tuple[dict[str, object], list[str]]:
    """Start the app with these settings. Return what it offers, and the tools it built."""
    built: list[str] = []

    class NotingToolbox(Toolbox):
        def __init__(self, tools: Sequence[Tool[Any]], tracer: LLMTracer | None = None) -> None:
            built.extend(tool.name for tool in tools)
            super().__init__(tools, tracer)

    monkeypatch.setattr("app.main.get_settings", lambda: settings)
    monkeypatch.setattr("app.main.Toolbox", NotingToolbox)
    app = create_app()
    async with app.router.lifespan_context(app):
        service: ChatService = app.state.chat_service
        return service.agent_info().model_dump(), built


async def test_agent_and_web_search_are_off_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    offered, tools = await read_agent(monkeypatch, Settings(_env_file=None))

    assert offered == {"available": False, "web_search": False, "model": None}
    assert tools == []  # nothing was built, so nothing can be reached by a mistake


async def test_agent_can_be_switched_on_without_the_web(monkeypatch: pytest.MonkeyPatch) -> None:
    offered, tools = await read_agent(monkeypatch, Settings(_env_file=None, agent_enabled=True))

    assert offered == {"available": True, "web_search": False, "model": "gpt-6-luna"}
    assert tools == ["search_documents", "summarize_document", "generate_report"]


async def test_web_search_needs_its_own_switch_and_a_key(monkeypatch: pytest.MonkeyPatch) -> None:
    offered, tools = await read_agent(
        monkeypatch,
        Settings(
            _env_file=None,
            agent_enabled=True,
            web_search_enabled=True,
            tavily_api_key=SecretStr("tvly-test-key"),
        ),
    )

    assert offered == {"available": True, "web_search": True, "model": "gpt-6-luna"}
    assert tools == ["search_documents", "summarize_document", "generate_report", "web_search"]


async def test_agent_always_asks_the_default_model_even_if_the_local_one_is_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    offered, _ = await read_agent(
        monkeypatch, Settings(_env_file=None, agent_enabled=True, local_model_enabled=True)
    )

    assert offered["model"] == "gpt-6-luna"
