"""Tests for the routes of the login with Google: /api/v1/auth/google...

Google, Redis and PostgreSQL are fakes in memory. Everything between them is real: the
routes, the rate limits, the service, the check of the token and the nonce store.
"""

import json
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from redis.exceptions import ConnectionError as RedisConnectionError

from app.api.dependencies import (
    get_auth_service,
    get_google_auth_service,
    get_google_client_id,
    get_session,
)
from app.api.rate_limits import (
    CHAT,
    GENERAL,
    GOOGLE_NONCE,
    LOGIN,
    LOGIN_ACCOUNT,
    REGISTER,
    UPLOAD,
    get_rate_limiter,
)
from app.core.config import Settings, get_settings
from app.core.rate_limit import Limit
from app.main import create_app
from app.models import User, UserRole
from app.services.auth import AuthService
from app.services.google_auth import GoogleAuthService, GoogleSignIn
from app.services.google_identity import GoogleKeys, GoogleTokenVerifier
from app.services.google_nonce import GoogleNonceStore
from tests.conftest import ReadLogs
from tests.google_fakes import (
    CERTS_URL,
    CLIENT_ID,
    GOOGLE_KEY,
    STRANGER_KEY,
    SUBJECT,
    FakeDatabase,
    FakeGoogle,
    FakeNonceRedis,
    nonce_store_with,
    token_of,
)
from tests.rate_limit_fakes import FakeRedis, limiter_with

# Small, so that a test reaches them quickly.
LIMITS = {
    LOGIN.name: Limit(3, 60),
    LOGIN_ACCOUNT: Limit(3, 900),
    REGISTER.name: Limit(2, 3600),
    GOOGLE_NONCE.name: Limit(4, 60),
    CHAT.name: Limit(2, 60),
    UPLOAD.name: Limit(2, 3600),
    GENERAL.name: Limit(50, 60),
}
EMAIL = "anna.muster@example.com"
NEW_ACCOUNT = {"full_name": "Ben Muster", "email": "ben@example.com", "password": "x" * 12}


class World:
    """The app with Google login switched on, and clients from different addresses."""

    def __init__(self, *, limits: bool = True) -> None:
        self.google = FakeGoogle()
        self.nonce_redis = FakeNonceRedis()
        self.limit_redis = FakeRedis()
        self.database = FakeDatabase()
        self.auth = AuthService(self.database, self.database, get_settings())
        keys = GoogleKeys(self.google.client(), CERTS_URL, timeout=5)
        self.nonces = nonce_store_with(self.nonce_redis, timeout=0.05)
        sign_in = GoogleSignIn(GoogleTokenVerifier(keys, CLIENT_ID), self.nonces)
        service = GoogleAuthService(self.database, self.database, sign_in, self.auth)
        self.app = create_app()
        limiter = limiter_with(self.limit_redis, LIMITS, timeout=0.05) if limits else None
        overrides = self.app.dependency_overrides
        overrides[get_rate_limiter] = lambda: limiter
        overrides[get_google_auth_service] = lambda: service
        overrides[get_google_client_id] = lambda: CLIENT_ID
        overrides[get_auth_service] = lambda: self.auth
        overrides[get_session] = lambda: None  # any database use would crash
        self._clients: list[AsyncClient] = []

    def client(self, address: str = "198.51.100.1") -> AsyncClient:
        transport = ASGITransport(app=self.app, client=(address, 50000))
        client = AsyncClient(transport=transport, base_url="http://test/api/v1/auth")
        self._clients.append(client)
        return client

    async def close(self) -> None:
        for client in self._clients:
            await client.aclose()


@pytest.fixture
async def world() -> AsyncIterator[World]:
    world = World()
    yield world
    await world.close()


@pytest.fixture
async def unlimited() -> AsyncIterator[World]:
    world = World(limits=False)
    yield world
    await world.close()


async def start(client: AsyncClient) -> dict[str, Any]:
    response = await client.post("/google/nonce")
    assert response.status_code == 200, response.text
    started: dict[str, Any] = response.json()
    return started


def body_for(started: dict[str, Any], **claims: object) -> dict[str, str]:
    """What the page sends after the click: the token of Google, and its own secret."""
    token = token_of(GOOGLE_KEY, "key-1", nonce=started["nonce"], **claims)
    return {"credential": token, "secret": started["secret"]}


async def log_in(client: AsyncClient, **claims: object) -> httpx.Response:
    return await client.post("/google", json=body_for(await start(client), **claims))


# --- switched off ---


@pytest.fixture
async def switched_off() -> AsyncIterator[AsyncClient]:
    """The app as it is by default: GOOGLE_AUTH_ENABLED is false."""
    app = create_app()
    app.dependency_overrides[get_session] = lambda: None
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api/v1/auth"
    ) as client:
        yield client


async def test_switched_off_the_routes_answer_like_paths_that_do_not_exist(
    switched_off: AsyncClient,
) -> None:
    good = {"credential": token_of(), "secret": "A" * 43}

    answers = [
        await switched_off.post("/google/nonce"),
        await switched_off.post("/google", json=good),
        await switched_off.post("/google", json={}),  # 404 comes before 422
    ]

    for answer in answers:
        assert answer.status_code == 404
        assert answer.json() == {
            "code": "not_found",
            "message": "Not Found",
            "request_id": answer.headers["X-Request-ID"],
        }


async def test_switched_off_the_page_is_told_that_there_is_no_google_login(
    switched_off: AsyncClient,
) -> None:
    response = await switched_off.get("/providers")

    assert response.status_code == 200
    assert response.json() == {"google": None, "registration": True}


def test_dependencies_read_the_switch_and_the_id_from_the_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    on = Settings(_env_file=None, google_auth_enabled=True, google_client_id=CLIENT_ID)
    # An ID alone does not switch it on.
    off = Settings(_env_file=None, google_auth_enabled=False, google_client_id=CLIENT_ID)

    monkeypatch.setattr("app.api.dependencies.get_settings", lambda: on)
    assert get_google_client_id() == CLIENT_ID
    monkeypatch.setattr("app.api.dependencies.get_settings", lambda: off)
    assert get_google_client_id() is None


async def test_switched_on_the_routes_use_what_startup_has_built(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = Settings(_env_file=None, google_auth_enabled=True, google_client_id=CLIENT_ID)
    monkeypatch.setattr("app.api.dependencies.get_settings", lambda: settings)
    app = create_app()
    app.dependency_overrides[get_session] = lambda: None
    redis = FakeNonceRedis()
    keys = GoogleKeys(FakeGoogle().client(), CERTS_URL, timeout=5)
    app.state.google = GoogleSignIn(GoogleTokenVerifier(keys, CLIENT_ID), nonce_store_with(redis))

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/api/v1/auth"
    ) as client:
        providers = await client.get("/providers")
        started = await client.post("/google/nonce")

    assert providers.json() == {"google": {"client_id": CLIENT_ID}, "registration": True}
    assert started.status_code == 200
    assert len(redis.entries) == 1


@pytest.mark.parametrize("enabled", [True, False])
async def test_startup_builds_the_google_login_only_if_it_is_switched_on(
    monkeypatch: pytest.MonkeyPatch, enabled: bool
) -> None:
    settings = Settings(
        _env_file=None,
        google_auth_enabled=enabled,
        google_client_id=CLIENT_ID,
        google_nonce_ttl_seconds=120,
    )
    monkeypatch.setattr("app.main.get_settings", lambda: settings)
    app = create_app()

    async with app.router.lifespan_context(app):  # nothing connects yet
        google = app.state.google

    if not enabled:
        assert google is None
        return
    assert isinstance(google, GoogleSignIn)
    assert isinstance(google.verifier, GoogleTokenVerifier)
    assert isinstance(google.nonces, GoogleNonceStore)
    assert google.nonces._ttl_seconds == 120
    assert google.verifier._client_id == CLIENT_ID
    keys = google.verifier._keys
    assert isinstance(keys, GoogleKeys)
    # The keys come from Google and from nowhere else, and no redirect is followed.
    assert keys._url == "https://www.googleapis.com/oauth2/v3/certs"
    assert keys._client.follow_redirects is False


# --- the first step: the nonce ---


async def test_page_is_told_the_public_client_id(world: World) -> None:
    response = await world.client().get("/providers")

    assert response.status_code == 200
    assert response.json() == {"google": {"client_id": CLIENT_ID}, "registration": True}


async def test_start_gives_a_nonce_and_a_secret_that_nobody_may_keep(world: World) -> None:
    client = world.client()

    first, second = await client.post("/google/nonce"), await client.post("/google/nonce")

    assert first.status_code == 200
    assert first.json().keys() == {"nonce", "secret", "expires_in"}
    assert first.json()["expires_in"] == 600
    assert first.headers["Cache-Control"] == "no-store"
    texts = [answer.json()[name] for answer in (first, second) for name in ("nonce", "secret")]
    assert len(set(texts)) == 4
    assert {len(text) for text in texts} == {43}
    assert len(world.nonce_redis.entries) == 2


# --- the second step: the login ---


async def test_full_path_from_the_start_to_the_tokens(world: World) -> None:
    client = world.client()

    response = await log_in(client)

    assert response.status_code == 200, response.text
    assert response.headers["Cache-Control"] == "no-store"
    tokens = response.json()
    # Exactly what a password login returns.
    assert tokens.keys() == {"access_token", "refresh_token", "token_type", "expires_in"}
    assert (tokens["token_type"], tokens["expires_in"]) == ("bearer", 900)
    me = await client.get("/me", headers={"Authorization": f"Bearer {tokens['access_token']}"})
    assert me.status_code == 200
    assert (me.json()["email"], me.json()["full_name"]) == (EMAIL, "Anna Muster")
    assert me.json()["role"] == "user"
    refreshed = await client.post("/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert refreshed.status_code == 200
    [user] = world.database.users
    assert (user.google_sub, user.password_hash) == (SUBJECT, None)


async def test_second_login_finds_the_same_account(world: World) -> None:
    client = world.client()
    first = (await log_in(client)).json()

    second = (await log_in(client)).json()

    assert len(world.database.users) == 1
    for tokens in (first, second):
        headers = {"Authorization": f"Bearer {tokens['access_token']}"}
        assert (await client.get("/me", headers=headers)).json()["email"] == EMAIL


async def test_token_cannot_be_sent_twice_and_not_without_its_secret(world: World) -> None:
    client = world.client("198.51.100.1")
    started = await start(client)
    body = body_for(started)

    wrong_secret = await world.client("198.51.100.2").post(
        "/google", json=body | {"secret": "A" * 43}
    )
    first = await client.post("/google", json=body)
    replay = await world.client("198.51.100.3").post("/google", json=body)

    assert first.status_code == 200  # the wrong secret before it has not spoiled it
    for refused in (wrong_secret, replay):
        assert refused.status_code == 401
        assert refused.json() == {
            "code": "google_nonce_invalid",
            "message": "This sign-in with Google has expired. Please try again.",
            "request_id": refused.headers["X-Request-ID"],
        }
        assert refused.headers["WWW-Authenticate"] == "Bearer"
    assert len(world.database.users) == 1


async def test_login_that_took_too_long_is_refused(world: World) -> None:
    client = world.client()
    started = await start(client)
    world.nonce_redis.later(601)

    response = await client.post("/google", json=body_for(started))

    assert (response.status_code, response.json()["code"]) == (401, "google_nonce_invalid")
    assert world.database.users == []


@pytest.mark.parametrize(
    ("claims", "status", "code"),
    [
        ({"aud": "another-site.apps.googleusercontent.com"}, 401, "google_token_invalid"),
        ({"iss": "https://accounts.example.com"}, 401, "google_token_invalid"),
        ({"exp": 1}, 401, "google_token_invalid"),
        ({"sub": None}, 401, "google_token_invalid"),
        ({"email_verified": False}, 403, "google_email_not_verified"),
    ],
)
async def test_bad_token_is_refused_and_its_nonce_stays(
    world: World, claims: dict[str, object], status: int, code: str
) -> None:
    client = world.client()
    started = await start(client)

    response = await client.post("/google", json=body_for(started, **claims))

    assert (response.status_code, response.json()["code"]) == (status, code)
    assert world.database.users == []
    assert len(world.nonce_redis.entries) == 1  # claims first, nonce second
    assert (await client.post("/google", json=body_for(started))).status_code == 200


async def test_token_of_a_stranger_is_refused(world: World) -> None:
    client = world.client()
    started = await start(client)
    forged = token_of(STRANGER_KEY, "key-1", nonce=started["nonce"], email="admin@example.com")

    response = await client.post(
        "/google", json={"credential": forged, "secret": started["secret"]}
    )

    assert (response.status_code, response.json()["code"]) == (401, "google_token_invalid")
    assert world.database.users == []


async def test_email_with_an_account_is_refused_and_nothing_is_connected(world: World) -> None:
    existing = world.database.save(
        User(email=EMAIL, password_hash="hash-of-a-password", role=UserRole.ADMIN)  # noqa: S106
    )

    response = await log_in(world.client())

    assert response.status_code == 409
    assert response.json() == {
        "code": "account_exists",
        "message": (
            "An account with this email already exists. Log in with your email and password."
        ),
        "request_id": response.headers["X-Request-ID"],
    }
    assert world.database.users == [existing]
    assert (existing.google_sub, existing.password_hash) == (None, "hash-of-a-password")


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({}, "body.credential"),
        ({"credential": "x"}, "body.secret"),
        ({"secret": "x"}, "body.credential"),
        ({"credential": "", "secret": "x"}, "body.credential"),
        ({"credential": "x", "secret": ""}, "body.secret"),
        ({"credential": "x" * 4097, "secret": "x"}, "body.credential"),
        ({"credential": "x", "secret": "x" * 129}, "body.secret"),
        ({"credential": ["x"], "secret": "x"}, "body.credential"),
        ({"credential": "x", "secret": 5}, "body.secret"),
        ({"credential": "x", "secret": "x", "role": "admin"}, "body.role"),
        ({"credential": "x", "secret": "x", "email": "a@example.com"}, "body.email"),
        ({"credential": "x", "secret": "x", "nonce": "x"}, "body.nonce"),
    ],
)
async def test_bad_request_is_refused_without_repeating_what_was_sent(
    world: World, body: dict[str, Any], field: str
) -> None:
    body = {
        name: "PRIVATE-" + value if isinstance(value, str) and value else value
        for name, value in body.items()
    }

    response = await world.client().post("/google", json=body)

    assert response.status_code == 422
    assert field in response.json()["message"]
    assert "PRIVATE" not in response.text
    assert world.nonce_redis.calls == 0


@pytest.mark.parametrize(
    "body",
    [
        {"credential": "not-a-token", "secret": "A" * 43},
        {"credential": "a.b.c", "secret": "A" * 43},
        {"credential": "\ud800", "secret": "A" * 43},  # half a character
        {"credential": "x", "secret": "\ud800"},
    ],
)
async def test_text_that_is_no_token_is_an_ordinary_refusal_and_never_a_crash(
    world: World, body: dict[str, str]
) -> None:
    raw = json.dumps(body)  # keeps "\ud800" as an escape, as somebody would send it

    response = await world.client().post(
        "/google", content=raw, headers={"Content-Type": "application/json"}
    )

    assert (response.status_code, response.json()["code"]) == (401, "google_token_invalid")


# --- rate limits ---


async def test_too_many_starts_from_one_address_are_refused(world: World) -> None:
    here, elsewhere = world.client("198.51.100.1"), world.client("198.51.100.2")
    for _ in range(4):
        assert (await here.post("/google/nonce")).status_code == 200

    refused = await here.post("/google/nonce")
    other = await elsewhere.post("/google/nonce")

    assert refused.status_code == 429
    assert refused.headers["Retry-After"] == "60"
    assert refused.json()["code"] == "rate_limited"
    assert other.status_code == 200  # another address has its own counter
    assert len(world.nonce_redis.entries) == 5  # the refused one saved nothing


async def test_starts_do_not_use_up_the_logins_of_an_address(world: World) -> None:
    """A page starts a login when it opens. That must not lock the password login."""
    client = world.client()
    for _ in range(4):
        await client.post("/google/nonce")

    response = await client.post(
        "/login", json={"email": "nobody@example.com", "password": "wrong horse battery"}
    )

    assert response.status_code == 401  # looked at, and not 429


async def test_google_logins_and_password_logins_share_the_limit_of_an_address(
    world: World,
) -> None:
    client = world.client()
    started = [await start(client) for _ in range(3)]
    password = {"email": "nobody@example.com", "password": "wrong horse battery"}
    assert (await client.post("/login", json=password)).status_code == 401
    assert (await client.post("/google", json=body_for(started[0]))).status_code == 200
    assert (await client.post("/google", json=body_for(started[1]))).status_code == 200
    keys_fetched = len(world.google.requests)
    entries = dict(world.nonce_redis.entries)

    refused = await client.post("/google", json=body_for(started[2]))

    assert refused.status_code == 429
    assert refused.headers["Retry-After"] == "60"
    # Refused before anything was done for it: the token was not checked, the nonce is
    # still there.
    assert len(world.google.requests) == keys_fetched
    assert world.nonce_redis.entries == entries
    assert (await client.post("/login", json=password)).status_code == 429


async def test_new_accounts_with_google_count_like_registrations(world: World) -> None:
    """Two new accounts an hour from one address in this test, whichever way they are made."""
    people = [{"sub": str(number), "email": f"p{number}@example.com"} for number in range(3)]
    clients = [world.client("198.51.100.1") for _ in range(3)]
    # Three addresses for the limit of logins would hide what is tested here, so each
    # login waits for a new minute.
    assert (await log_in(clients[0], **people[0])).status_code == 200
    world.limit_redis.later(61)
    assert (await log_in(clients[1], **people[1])).status_code == 200
    world.limit_redis.later(61)

    third = await log_in(clients[2], **people[2])
    form = await clients[2].post("/register", json=NEW_ACCOUNT)

    assert third.status_code == 429
    assert third.json()["code"] == "rate_limited"
    assert form.status_code == 429  # the registration form has the same counter
    assert [user.email for user in world.database.users] == ["p0@example.com", "p1@example.com"]


async def test_registrations_with_a_password_count_for_google_as_well(world: World) -> None:
    client = world.client()
    for number in range(2):
        account = NEW_ACCOUNT | {"email": f"form{number}@example.com"}
        assert (await client.post("/register", json=account)).status_code == 201

    response = await log_in(client)

    assert response.status_code == 429
    assert len(world.database.users) == 2


async def test_user_who_has_an_account_can_log_in_when_no_new_accounts_are_allowed(
    world: World,
) -> None:
    client = world.client()
    assert (await log_in(client)).status_code == 200
    for number in range(2):
        account = NEW_ACCOUNT | {"email": f"form{number}@example.com"}
        await client.post("/register", json=account)
    world.limit_redis.later(61)

    response = await log_in(client)  # a login, not a registration

    assert response.status_code == 200


async def test_refused_connection_does_not_count_as_a_new_account(world: World) -> None:
    world.database.save(User(email=EMAIL, password_hash="x", role=UserRole.USER))  # noqa: S106
    client = world.client()
    for _ in range(2):
        assert (await log_in(client)).status_code == 409
    world.limit_redis.later(61)

    response = await log_in(client, sub="777", email="new@example.com")

    assert response.status_code == 200


async def test_login_works_when_nothing_is_counted(unlimited: World) -> None:
    """RATE_LIMIT_ENABLED=false, as in most tests: a new account needs no counter then."""
    client = unlimited.client()

    assert (await log_in(client)).status_code == 200
    assert (await log_in(client)).status_code == 200
    assert len(unlimited.database.users) == 1
    assert unlimited.limit_redis.calls == 0


# --- Redis and Google are away ---


@pytest.mark.parametrize("hangs", [False, True])
async def test_without_the_counters_nobody_can_start_or_log_in(world: World, hangs: bool) -> None:
    client = world.client()
    started = await start(client)
    world.limit_redis.hangs = hangs
    world.limit_redis.problem = None if hangs else RedisConnectionError("Connection refused")

    answers = [
        await client.post("/google/nonce"),
        await client.post("/google", json=body_for(started)),
    ]

    for answer in answers:
        assert answer.status_code == 503
        assert answer.json()["code"] == "rate_limit_unavailable"
    assert world.database.users == []
    assert len(world.nonce_redis.entries) == 1  # nothing new, and nothing used up
    # Asking what exists only reads, and still works.
    assert (await client.get("/providers")).status_code == 200


@pytest.mark.parametrize("hangs", [False, True])
async def test_without_redis_nobody_can_start_or_log_in_even_if_nothing_is_counted(
    unlimited: World, hangs: bool
) -> None:
    """RATE_LIMIT_ENABLED=false must not make the login work without its nonce."""
    client = unlimited.client()
    started = await start(client)
    unlimited.nonce_redis.hangs = hangs
    unlimited.nonce_redis.problem = None if hangs else RedisConnectionError("Connection refused")

    answers = [
        await client.post("/google/nonce"),
        await client.post("/google", json=body_for(started)),
    ]

    for answer in answers:
        assert answer.status_code == 503
        assert answer.json() == {
            "code": "google_unavailable",
            "message": "Google login is not available right now. Try again.",
            "request_id": answer.headers["X-Request-ID"],
        }
    assert unlimited.database.users == []
    assert unlimited.database.reads == 0


async def test_without_the_keys_of_google_nobody_is_let_in_and_can_try_again(
    world: World,
) -> None:
    client = world.client()
    started = await start(client)
    world.google.problem = httpx.ConnectError("no route")

    response = await client.post("/google", json=body_for(started))

    assert (response.status_code, response.json()["code"]) == (503, "google_unavailable")
    assert world.database.users == []
    assert len(world.nonce_redis.entries) == 1  # the same click can be sent again later


# --- nothing private in the logs ---


async def test_logs_of_a_whole_login_hold_no_token_secret_nonce_or_email(
    world: World, read_logs: ReadLogs
) -> None:
    client = world.client()
    started = await start(client)
    body = body_for(started)
    tokens = (await client.post("/google", json=body)).json()
    await client.post("/google", json=body)  # a replay
    await client.post("/google", json=body | {"secret": "B" * 43})

    written = str(read_logs())

    assert "google_login_succeeded" in written
    assert "google_nonce_refused" in written
    for private in (
        body["credential"],
        body["credential"].split(".")[1],
        started["nonce"],
        started["secret"],
        "B" * 43,
        tokens["access_token"],
        tokens["refresh_token"],
        SUBJECT,
        EMAIL,
        "Anna",
    ):
        assert private not in written
