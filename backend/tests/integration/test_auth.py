"""Registration, login and roles through HTTP, with the real test database."""

import asyncio
from collections.abc import AsyncIterator

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.api.dependencies import AdminUser, get_session
from app.core.database import create_session_factory
from app.main import create_app
from app.models import User, UserRole
from app.repositories.user import DuplicateEmailError, UserRepository
from tests.conftest import ReadLogs

pytestmark = pytest.mark.integration

PASSWORD = "correct horse battery"  # noqa: S105
ACCOUNT = {"email": "a@example.com", "password": PASSWORD}
NEW_ACCOUNT = ACCOUNT | {"full_name": "Anna Muster"}


def make_app() -> FastAPI:
    app = create_app()

    @app.get("/admin-only")  # the first real admin route comes in Phase 9.2
    async def admin_only(admin: AdminUser) -> str:
        return admin.email

    return app


def make_client(app: FastAPI) -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


@pytest.fixture
async def client(db_session: AsyncSession) -> AsyncIterator[AsyncClient]:
    """All requests of a test share its session, so everything is undone at the end."""

    def session_for_request() -> AsyncSession:
        # Forget loaded users, so each request reads the database like a real one.
        db_session.expunge_all()
        return db_session

    app = make_app()
    app.dependency_overrides[get_session] = session_for_request
    async with make_client(app) as client:
        yield client


async def register_and_login(client: AsyncClient) -> tuple[dict[str, str], str]:
    """Return the headers of a logged-in user, and their refresh token."""
    assert (await client.post("/api/v1/auth/register", json=NEW_ACCOUNT)).status_code == 201
    tokens = (await client.post("/api/v1/auth/login", json=ACCOUNT)).json()
    return {"Authorization": f"Bearer {tokens['access_token']}"}, tokens["refresh_token"]


async def test_full_path_from_registration_to_refresh(client: AsyncClient) -> None:
    registered = await client.post("/api/v1/auth/register", json=NEW_ACCOUNT)
    assert registered.status_code == 201
    assert registered.json().keys() == {"id", "email", "full_name", "role", "created_at"}
    assert registered.json()["full_name"] == "Anna Muster"
    assert registered.json()["role"] == "user"

    login = await client.post("/api/v1/auth/login", json=ACCOUNT)
    assert login.status_code == 200
    assert login.headers["Cache-Control"] == "no-store"
    assert login.json()["token_type"] == "bearer"  # noqa: S105
    assert login.json()["expires_in"] == 900

    async def who_am_i(access_token: str) -> object:
        response = await client.get(
            "/api/v1/auth/me", headers={"Authorization": f"Bearer {access_token}"}
        )
        assert response.status_code == 200
        return response.json()

    assert await who_am_i(login.json()["access_token"]) == registered.json()

    renewed = await client.post(
        "/api/v1/auth/refresh", json={"refresh_token": login.json()["refresh_token"]}
    )
    assert renewed.status_code == 200
    assert renewed.headers["Cache-Control"] == "no-store"
    assert await who_am_i(renewed.json()["access_token"]) == registered.json()


async def test_account_without_a_name_still_works(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Accounts from before the column existed."""
    await client.post("/api/v1/auth/register", json=NEW_ACCOUNT)
    await db_session.execute(update(User).values(full_name=None))

    login = await client.post("/api/v1/auth/login", json=ACCOUNT)
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    me = await client.get("/api/v1/auth/me", headers=headers)

    assert (login.status_code, me.status_code) == (200, 200)
    assert me.json()["full_name"] is None


async def test_stored_password_is_a_hash(client: AsyncClient, db_session: AsyncSession) -> None:
    await client.post("/api/v1/auth/register", json=NEW_ACCOUNT)

    stored = await db_session.scalar(select(User.password_hash))

    assert stored is not None
    assert stored.startswith("$argon2id$")
    assert PASSWORD not in stored


async def test_capital_letters_in_the_email_do_not_matter(client: AsyncClient) -> None:
    await client.post("/api/v1/auth/register", json=NEW_ACCOUNT)
    shouted = ACCOUNT | {"email": "A@EXAMPLE.COM"}

    again = await client.post("/api/v1/auth/register", json=NEW_ACCOUNT | shouted)
    login = await client.post("/api/v1/auth/login", json=shouted)

    assert again.status_code == 409
    assert again.json()["code"] == "email_taken"
    assert login.status_code == 200


async def test_login_does_not_reveal_which_emails_exist(client: AsyncClient) -> None:
    await client.post("/api/v1/auth/register", json=NEW_ACCOUNT)

    wrong = await client.post("/api/v1/auth/login", json=ACCOUNT | {"password": "wrong"})
    unknown = await client.post("/api/v1/auth/login", json=ACCOUNT | {"email": "b@example.com"})

    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json()["code"] == "invalid_credentials"
    assert {**wrong.json(), "request_id": ""} == {**unknown.json(), "request_id": ""}


async def test_refresh_token_cannot_be_used_as_an_access_token(client: AsyncClient) -> None:
    headers, refresh_token = await register_and_login(client)

    as_access = await client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {refresh_token}"}
    )
    as_refresh = await client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": headers["Authorization"].removeprefix("Bearer ")},
    )

    assert as_access.status_code == as_refresh.status_code == 401


async def test_deactivated_user_is_locked_out_at_once(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    headers, refresh_token = await register_and_login(client)
    assert (await client.get("/api/v1/auth/me", headers=headers)).status_code == 200

    await db_session.execute(update(User).values(is_active=False))

    me = await client.get("/api/v1/auth/me", headers=headers)
    refresh = await client.post("/api/v1/auth/refresh", json={"refresh_token": refresh_token})
    login = await client.post("/api/v1/auth/login", json=ACCOUNT)
    assert [me.status_code, refresh.status_code, login.status_code] == [401, 401, 401]


async def test_admin_route_checks_the_current_role(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The same token works or not, depending on the role stored right now."""
    headers, _ = await register_and_login(client)

    async def status_as(role: UserRole) -> int:
        await db_session.execute(update(User).values(role=role))
        return (await client.get("/admin-only", headers=headers)).status_code

    assert (await client.get("/admin-only")).status_code == 401
    assert await status_as(UserRole.USER) == 403
    assert await status_as(UserRole.ADMIN) == 200
    assert await status_as(UserRole.USER) == 403


async def test_403_uses_our_error_shape(client: AsyncClient) -> None:
    headers, _ = await register_and_login(client)

    response = await client.get("/admin-only", headers=headers)

    assert response.json()["code"] == "permission_denied"


async def test_repository_recognises_a_duplicate_email(db_session: AsyncSession) -> None:
    users = UserRepository(db_session)
    await users.add(User(email="a@example.com", password_hash="x"))  # noqa: S106

    with pytest.raises(DuplicateEmailError):
        await users.add(User(email="a@example.com", password_hash="x"))  # noqa: S106


async def test_simultaneous_registrations_create_one_account(
    db_engine: AsyncEngine, read_logs: ReadLogs
) -> None:
    """Each request needs its own connection, so this one really commits and cleans up.

    Also exercises the real get_session dependency.
    """
    app = make_app()
    factory = create_session_factory(db_engine)
    app.state.session_factory = factory
    try:
        async with make_client(app) as client:
            responses = await asyncio.gather(
                *(client.post("/api/v1/auth/register", json=NEW_ACCOUNT) for _ in range(5))
            )
        async with factory() as session:
            accounts = await session.scalar(select(func.count()).select_from(User))
    finally:
        async with factory() as session:
            await session.execute(delete(User).where(User.email == ACCOUNT["email"]))
            await session.commit()

    assert sorted(response.status_code for response in responses) == [201, 409, 409, 409, 409]
    assert accounts == 1
    logs = str(read_logs())
    assert ACCOUNT["email"] not in logs
    assert NEW_ACCOUNT["full_name"] not in logs
    assert "$argon2id$" not in logs
