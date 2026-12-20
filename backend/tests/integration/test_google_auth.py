"""Login with Google through HTTP, with the real test database and the real Redis.

Only Google is a fake: its keys and its tokens are made in tests/google_fakes.py. The nonces
are in database 1 of the Docker Redis, under a prefix of this test run only.
"""

import asyncio
from collections.abc import AsyncIterator
from typing import Any
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.api.dependencies import get_google_sign_in, get_session
from app.core.database import create_session_factory
from app.main import create_app
from app.models import ChatSession, Document, User, UserRole
from app.repositories.user import DuplicateGoogleAccountError, UserRepository
from app.services.google_auth import GoogleSignIn
from app.services.google_identity import GoogleKeys, GoogleTokenVerifier
from app.services.google_nonce import GoogleNonceStore
from tests.conftest import ReadLogs
from tests.google_fakes import CERTS_URL, CLIENT_ID, GOOGLE_KEY, SUBJECT, FakeGoogle, token_of
from tests.integration.conftest import REDIS_URL
from tests.integration.test_models import make_document

pytestmark = pytest.mark.integration

EMAIL = "anna.muster@example.com"  # the one in the tokens of the tests, in lowercase
PASSWORD = "correct horse battery"  # noqa: S105
PASSWORD_ACCOUNT = {"full_name": "Anna Muster", "email": EMAIL, "password": PASSWORD}
API = "/api/v1/auth"


@pytest.fixture
async def redis() -> AsyncIterator[Redis]:
    client = Redis.from_url(REDIS_URL.removesuffix("/0") + "/1")
    yield client
    await client.aclose()


@pytest.fixture
async def sign_in(redis: Redis) -> AsyncIterator[GoogleSignIn]:
    """The real check of the token and the real nonce store. Its keys are deleted afterwards."""
    prefix = f"test-google-{uuid4().hex}"
    keys = GoogleKeys(FakeGoogle().client(), CERTS_URL, timeout=5)
    yield GoogleSignIn(
        GoogleTokenVerifier(keys, CLIENT_ID),
        GoogleNonceStore(redis, ttl_seconds=600, timeout=2, prefix=prefix),
    )
    left = [key async for key in redis.scan_iter(match=f"{prefix}:*")]
    if left:
        await redis.delete(*left)


def make_app(sign_in: GoogleSignIn) -> FastAPI:
    app = create_app()
    app.dependency_overrides[get_google_sign_in] = lambda: sign_in
    return app


@pytest.fixture
async def client(db_session: AsyncSession, sign_in: GoogleSignIn) -> AsyncIterator[AsyncClient]:
    """All requests of a test share its session, so everything is undone at the end."""

    def session_for_request() -> AsyncSession:
        # Forget loaded users, so each request reads the database like a real one.
        db_session.expunge_all()
        return db_session

    app = make_app(sign_in)
    app.dependency_overrides[get_session] = session_for_request
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client


async def start(client: AsyncClient) -> dict[str, Any]:
    response = await client.post(f"{API}/google/nonce")
    assert response.status_code == 200, response.text
    started: dict[str, Any] = response.json()
    return started


def body_for(started: dict[str, Any], **claims: object) -> dict[str, str]:
    token = token_of(GOOGLE_KEY, "key-1", nonce=started["nonce"], **claims)
    return {"credential": token, "secret": started["secret"]}


async def log_in(client: AsyncClient, **claims: object) -> httpx.Response:
    return await client.post(f"{API}/google", json=body_for(await start(client), **claims))


def bearer(tokens: dict[str, Any]) -> dict[str, str]:
    return {"Authorization": f"Bearer {tokens['access_token']}"}


async def users_in(session: AsyncSession) -> list[User]:
    session.expunge_all()
    return list(await session.scalars(select(User).order_by(User.created_at)))


async def test_full_path_from_the_first_click_to_a_working_login(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    response = await log_in(client)

    assert response.status_code == 200, response.text
    tokens = response.json()
    me = await client.get(f"{API}/me", headers=bearer(tokens))
    assert me.status_code == 200
    assert me.json().keys() == {"id", "email", "full_name", "role", "created_at"}
    assert (me.json()["email"], me.json()["full_name"]) == (EMAIL, "Anna Muster")
    assert me.json()["role"] == "user"
    refreshed = await client.post(f"{API}/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert refreshed.status_code == 200
    assert (await client.get(f"{API}/me", headers=bearer(refreshed.json()))).status_code == 200
    [user] = await users_in(db_session)
    assert (user.google_sub, user.password_hash) == (SUBJECT, None)
    assert (user.role, user.is_active) == (UserRole.USER, True)


async def test_second_login_is_the_same_account_even_with_a_new_email(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    first = (await client.get(f"{API}/me", headers=bearer((await log_in(client)).json()))).json()

    response = await log_in(client, email="new.address@example.com", name="New Name")

    again = (await client.get(f"{API}/me", headers=bearer(response.json()))).json()
    assert again == first  # the same id, and nothing of it was changed
    assert len(await users_in(db_session)) == 1


async def test_account_made_with_google_has_no_password_to_guess(client: AsyncClient) -> None:
    assert (await log_in(client)).status_code == 200

    for password in ("", "None", "null", PASSWORD):
        response = await client.post(f"{API}/login", json={"email": EMAIL, "password": password})
        assert response.status_code == 401
        assert response.json()["code"] == "invalid_credentials"
    # And the registration form does not give the email away to a second account.
    taken = await client.post(f"{API}/register", json=PASSWORD_ACCOUNT)
    assert (taken.status_code, taken.json()["code"]) == (409, "email_taken")


async def test_password_account_with_the_same_email_is_never_connected(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """It keeps its password, its role and its data, and gets no Google account."""
    assert (await client.post(f"{API}/register", json=PASSWORD_ACCOUNT)).status_code == 201
    await db_session.execute(update(User).values(role=UserRole.ADMIN))
    [before] = await users_in(db_session)
    db_session.add(make_document(before.id))
    db_session.add(ChatSession(user_id=before.id, title="An old question"))
    await db_session.flush()
    snapshot = (before.id, before.password_hash, before.role, before.updated_at)

    response = await log_in(client)

    assert (response.status_code, response.json()["code"]) == (409, "account_exists")
    assert "access_token" not in response.text
    [after] = await users_in(db_session)
    assert (after.id, after.password_hash, after.role, after.updated_at) == snapshot
    assert after.google_sub is None
    assert await db_session.scalar(select(func.count()).select_from(Document)) == 1
    assert await db_session.scalar(select(func.count()).select_from(ChatSession)) == 1
    # The owner still logs in as before.
    login = await client.post(f"{API}/login", json={"email": EMAIL, "password": PASSWORD})
    assert login.status_code == 200


async def test_existing_google_user_keeps_role_documents_and_chats(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    admin = User(
        email="boss@example.com", google_sub=SUBJECT, role=UserRole.ADMIN, full_name="Boss"
    )
    db_session.add(admin)
    await db_session.flush()
    db_session.add(make_document(admin.id))
    db_session.add(ChatSession(user_id=admin.id, title="An old question"))
    await db_session.flush()
    admin_id = admin.id

    response = await log_in(client, name="Somebody Else")

    assert response.status_code == 200
    me = (await client.get(f"{API}/me", headers=bearer(response.json()))).json()
    assert (me["id"], me["role"], me["full_name"]) == (str(admin_id), "admin", "Boss")
    assert me["email"] == "boss@example.com"
    assert len(await users_in(db_session)) == 1
    assert await db_session.scalar(select(func.count()).select_from(Document)) == 1
    assert await db_session.scalar(select(func.count()).select_from(ChatSession)) == 1


async def test_token_works_once_and_only_with_the_secret_of_its_browser(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    started, other = await start(client), await start(client)
    body = body_for(started)

    wrong = [
        await client.post(f"{API}/google", json=body | {"secret": other["secret"]}),
        await client.post(f"{API}/google", json=body | {"secret": "A" * 43}),
    ]
    first = await client.post(f"{API}/google", json=body)
    replay = await client.post(f"{API}/google", json=body)

    assert first.status_code == 200  # the wrong secrets before it have not spoiled it
    for refused in (*wrong, replay):
        assert (refused.status_code, refused.json()["code"]) == (401, "google_nonce_invalid")
    assert len(await users_in(db_session)) == 1


async def test_deactivated_google_user_is_locked_out(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    tokens = (await log_in(client)).json()
    await db_session.execute(update(User).values(is_active=False))

    again = await log_in(client)
    me = await client.get(f"{API}/me", headers=bearer(tokens))

    assert (again.status_code, again.json()["code"]) == (401, "google_token_invalid")
    assert me.status_code == 401


async def test_repository_finds_by_google_account_and_recognises_a_duplicate(
    db_session: AsyncSession,
) -> None:
    users = UserRepository(db_session)
    await users.add(User(email="a@example.com", google_sub="111"))
    await users.add(User(email="p@example.com", password_hash="x"))  # noqa: S106

    found = await users.get_by_google_sub("111")
    assert found is not None
    assert found.email == "a@example.com"
    assert await users.get_by_google_sub("999") is None
    assert await users.get_by_google_sub("") is None

    with pytest.raises(DuplicateGoogleAccountError):
        async with db_session.begin_nested():
            await users.add(User(email="b@example.com", google_sub="111"))


async def test_many_first_logins_at_the_same_moment_make_one_account(
    db_engine: AsyncEngine, sign_in: GoogleSignIn, read_logs: ReadLogs
) -> None:
    """The same Google account in several tabs, each with its own nonce. Each request has
    its own connection, so this one really commits and cleans up.

    Also exercises the real get_session dependency, and the rollback after the database
    has refused a second row.
    """
    app = make_app(sign_in)
    factory = create_session_factory(db_engine)
    app.state.session_factory = factory
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            bodies = [body_for(await start(client)) for _ in range(8)]
            responses = await asyncio.gather(
                *(client.post(f"{API}/google", json=body) for body in bodies)
            )
            ids = {
                (await client.get(f"{API}/me", headers=bearer(response.json()))).json().get("id")
                for response in responses
                if response.status_code == 200
            }
        async with factory() as session:
            accounts = list(await session.scalars(select(User)))
    finally:
        async with factory() as session:
            await session.execute(delete(User).where(User.email == EMAIL))
            await session.commit()

    # Nobody was refused: the ones that came too late logged in to the account of the first.
    assert [response.status_code for response in responses] == [200] * 8
    assert len(accounts) == 1
    assert ids == {str(accounts[0].id)}
    assert (accounts[0].google_sub, accounts[0].role) == (SUBJECT, UserRole.USER)
    events = [line["event"] for line in read_logs()]
    assert events.count("google_user_registered") == 1
    assert events.count("google_login_succeeded") == 8


async def test_many_copies_of_one_token_at_the_same_moment_log_in_once(
    db_engine: AsyncEngine, sign_in: GoogleSignIn
) -> None:
    """A stolen copy that is sent at the same moment as the real one."""
    app = make_app(sign_in)
    factory = create_session_factory(db_engine)
    app.state.session_factory = factory
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            body = body_for(await start(client))
            responses = await asyncio.gather(
                *(client.post(f"{API}/google", json=body) for _ in range(10))
            )
        async with factory() as session:
            accounts = await session.scalar(select(func.count()).select_from(User))
    finally:
        async with factory() as session:
            await session.execute(delete(User).where(User.email == EMAIL))
            await session.commit()

    statuses = sorted(response.status_code for response in responses)
    assert statuses == [200] + [401] * 9
    assert accounts == 1


async def test_google_and_the_registration_form_at_the_same_moment_make_one_account(
    db_engine: AsyncEngine, sign_in: GoogleSignIn
) -> None:
    """Whoever is first gets the email. The other is refused, and nothing is connected."""
    app = make_app(sign_in)
    factory = create_session_factory(db_engine)
    app.state.session_factory = factory
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            body = body_for(await start(client))
            google, form = await asyncio.gather(
                client.post(f"{API}/google", json=body),
                client.post(f"{API}/register", json=PASSWORD_ACCOUNT),
            )
        async with factory() as session:
            accounts = list(await session.scalars(select(User)))
    finally:
        async with factory() as session:
            await session.execute(delete(User).where(User.email == EMAIL))
            await session.commit()

    assert sorted([google.status_code, form.status_code]) in ([200, 409], [201, 409])
    [account] = accounts
    # Either a Google account or a password account, never one row with both.
    assert (account.google_sub is None) != (account.password_hash is None)
    if google.status_code == 409:
        assert google.json()["code"] == "account_exists"
    else:
        assert form.json()["code"] == "email_taken"
