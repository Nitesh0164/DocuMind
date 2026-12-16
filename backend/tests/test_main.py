"""Tests for the application factory."""

from collections.abc import AsyncIterator

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import create_app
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
