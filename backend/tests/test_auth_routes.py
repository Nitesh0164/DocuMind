"""Tests for what the auth routes refuse before they need a database."""

import json
from collections.abc import AsyncIterator
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.dependencies import get_auth_service, get_registration_enabled, get_session
from app.core.config import get_settings
from app.main import create_app
from app.schemas.auth import RegisterRequest
from app.services.auth import AuthService

GOOD = {"full_name": "Anna Muster", "email": "a@example.com", "password": "correct horse battery"}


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
        ({"password": "x" * 8}, "body.password"),
        ({"password": "x" * 129}, "body.password"),
        ({"full_name": ""}, "body.full_name"),
        ({"full_name": " \t "}, "body.full_name"),
        ({"full_name": "\u200b\u200b"}, "body.full_name"),  # it would look empty
        ({"full_name": "12345"}, "body.full_name"),
        ({"full_name": "x" * 101}, "body.full_name"),
        ({"full_name": "Anna\x00"}, "body.full_name"),  # PostgreSQL cannot store it
        ({"full_name": "Anna\u202eretsuM"}, "body.full_name"),  # would turn the text around
        ({"confirm_password": "correct horse battery"}, "body.confirm_password"),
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


async def test_registration_needs_a_name(client: AsyncClient) -> None:
    body = {key: value for key, value in GOOD.items() if key != "full_name"}

    response = await client.post("/register", json=body)

    assert response.status_code == 422
    assert "body.full_name" in response.json()["message"]


def test_nine_characters_are_enough_for_a_password() -> None:
    request = RegisterRequest.model_validate(GOOD | {"password": "x" * 9})

    assert request.password.get_secret_value() == "x" * 9


async def test_half_a_character_in_a_name_is_refused(client: AsyncClient) -> None:
    content = json.dumps(GOOD | {"full_name": "Anna \ud800"})

    response = await client.post(
        "/register", content=content, headers={"content-type": "application/json"}
    )

    assert response.status_code == 422


@pytest.mark.parametrize(
    ("sent", "saved"),
    [
        ("  Anna \n  Muster ", "Anna Muster"),
        ("José O\u2019Connor-Núñez", "José O\u2019Connor-Núñez"),
        ("नितेश शर्मा", "नितेश शर्मा"),
        ("王小明", "王小明"),
        ("علی\u200cرضا", "علی\u200cرضا"),  # an invisible character that Persian needs
        ("X", "X"),
        ("x" * 100, "x" * 100),
    ],
)
def test_names_of_all_kinds_are_accepted(sent: str, saved: str) -> None:
    assert RegisterRequest.model_validate(GOOD | {"full_name": sent}).full_name == saved


# --- a server that accepts no new accounts ---


class NoDatabase:
    """Any question to the database fails the test."""

    def __getattr__(self, name: str) -> object:
        raise AssertionError(f"the database was asked: {name}")


async def test_closed_server_answers_403_to_the_registration_form() -> None:
    app = create_app()
    settings = get_settings().model_copy(update={"registration_enabled": False})
    database: Any = NoDatabase()
    app.dependency_overrides[get_auth_service] = lambda: AuthService(database, database, settings)
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api/v1/auth"
    ) as client:
        response = await client.post("/register", json=GOOD)

    assert response.status_code == 403
    assert response.json()["code"] == "registration_closed"
    assert GOOD["password"] not in response.text


@pytest.mark.parametrize("enabled", [True, False])
async def test_page_is_told_whether_new_accounts_can_be_made(enabled: bool) -> None:
    app = create_app()
    app.dependency_overrides[get_registration_enabled] = lambda: enabled
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api/v1/auth"
    ) as client:
        response = await client.get("/providers")

    assert response.json() == {"google": None, "registration": enabled}


def test_registration_is_open_unless_the_owner_closes_it() -> None:
    assert get_settings().registration_enabled is True
    assert get_registration_enabled() is True
