"""Tests for what the auth routes refuse before they need a database."""

from collections.abc import AsyncIterator

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.dependencies import get_session
from app.main import create_app

GOOD = {"email": "a@example.com", "password": "correct horse battery"}


@pytest.fixture
async def client() -> AsyncIterator[AsyncClient]:
    app = create_app()
    app.dependency_overrides[get_session] = lambda: None  # any database use would crash
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api/v1/auth"
    ) as client:
        yield client


@pytest.mark.parametrize(
    ("changes", "field"),
    [
        ({"email": "not-an-email"}, "body.email"),
        ({"password": "x" * 11}, "body.password"),
        ({"password": "x" * 129}, "body.password"),
        ({"role": "admin"}, "body.role"),
        ({"is_active": True}, "body.is_active"),
    ],
)
async def test_bad_registration_is_refused_without_repeating_the_password(
    client: AsyncClient, changes: dict[str, str], field: str
) -> None:
    body = GOOD | changes

    response = await client.post("/register", json=body)

    assert response.status_code == 422
    assert field in response.json()["message"]
    assert str(body["password"]) not in response.text


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Authorization": "Bearer"},
        {"Authorization": "Bearer nonsense"},
        {"Authorization": "Basic YTpi"},
    ],
)
async def test_me_needs_a_valid_token(client: AsyncClient, headers: dict[str, str]) -> None:
    response = await client.get("/me", headers=headers)

    assert response.status_code == 401
    assert response.json()["code"] == "not_authenticated"
    assert response.headers["WWW-Authenticate"] == "Bearer"


async def test_refresh_refuses_nonsense(client: AsyncClient) -> None:
    response = await client.post("/refresh", json={"refresh_token": "nonsense"})

    assert response.status_code == 401
    assert "nonsense" not in response.text


@pytest.mark.parametrize("route", ["/register", "/login"])
async def test_password_that_is_not_real_text_is_refused(client: AsyncClient, route: str) -> None:
    r"""JSON can contain "\ud800", half of a character, which cannot be encoded or hashed."""
    half_character = rb'{"email": "a@example.com", "password": "\ud800 correct horse"}'

    response = await client.post(
        route, content=half_character, headers={"Content-Type": "application/json"}
    )

    assert response.status_code == 422
    assert "body.password" in response.json()["message"]
