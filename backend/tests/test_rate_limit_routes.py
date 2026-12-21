"""Tests for the rate limits of the routes: which rule, whose counter, and what happens when
Redis fails. The services are fakes, so each test can see what a refused request reached."""

from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta
from typing import BinaryIO
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from redis.exceptions import ConnectionError as RedisConnectionError

from app.api.dependencies import (
    get_auth_service,
    get_chat_service,
    get_document_service,
    get_health_service,
    get_session,
)
from app.api.rate_limits import (
    CHAT,
    DOCUMENT_DELETE,
    GENERAL,
    GOOGLE_NONCE,
    LOGIN,
    LOGIN_ACCOUNT,
    REFRESH,
    REGISTER,
    UPLOAD,
    get_rate_limiter,
    limits_of,
)
from app.core.config import Settings, get_settings
from app.core.exceptions import AuthenticationError
from app.core.rate_limit import Limit, RateLimitedError, RateLimiter
from app.core.security import InvalidTokenError, TokenType, create_token, decode_token
from app.main import create_app
from app.models import ContentType, Document, DocumentStatus, User, UserRole
from app.schemas.auth import AccessTokenResponse, TokenPairResponse
from app.schemas.chat import ChatDone, ChatText
from app.schemas.document import DocumentListResponse
from app.services.auth import Login
from app.services.health import HealthService
from tests.files import PDF
from tests.rate_limit_fakes import FakeRedis, limiter_with

# Small, so that a test reaches them quickly. The real numbers are tested at the end.
LIMITS = {
    LOGIN.name: Limit(2, 60),
    LOGIN_ACCOUNT: Limit(3, 900),
    REGISTER.name: Limit(2, 3600),
    GOOGLE_NONCE.name: Limit(2, 60),
    CHAT.name: Limit(2, 60),
    UPLOAD.name: Limit(2, 3600),
    DOCUMENT_DELETE.name: Limit(2, 60),
    GENERAL.name: Limit(3, 60),
}
ANNA, BEN = uuid4(), uuid4()
NOW = datetime.now(UTC)
NEW_ACCOUNT = {"full_name": "Anna Muster", "email": "a@example.com", "password": "x" * 12}
FILE = {"file": ("a.pdf", PDF, "application/pdf")}


def login_of(email: str) -> dict[str, str]:
    return {"email": email, "password": "wrong horse battery"}


def token_of(user_id: UUID, kind: TokenType = TokenType.ACCESS) -> dict[str, str]:
    token = create_token(
        user_id, kind, lifetime=timedelta(minutes=5), secret=get_settings().jwt_secret
    )
    return {"Authorization": f"Bearer {token}"}


class FakeAuth:
    """Counts what reaches it. Checking a token is real, finding the user is not."""

    def __init__(self) -> None:
        self.logins: list[str] = []
        self.registrations = 0
        self.refreshes = 0
        self.users_loaded = 0

    async def login(self, email: str, password: SecretStr) -> TokenPairResponse:
        self.logins.append(email)
        raise AuthenticationError("Wrong email or password")

    async def register(self, full_name: str, email: str, password: SecretStr) -> User:
        self.registrations += 1
        return User(
            id=uuid4(), email=email, full_name=full_name, role=UserRole.USER, created_at=NOW
        )

    async def refresh(self, refresh_token: str) -> AccessTokenResponse:
        self.refreshes += 1
        return AccessTokenResponse(access_token="new", expires_in=900)  # noqa: S106

    async def get_login_for_token(self, token: str, token_type: TokenType) -> Login:
        try:
            user_id = decode_token(token, token_type, secret=get_settings().jwt_secret)
        except InvalidTokenError:
            raise AuthenticationError("Not authenticated") from None
        self.users_loaded += 1
        return Login(User(id=user_id, email="x@example.com", role=UserRole.USER, created_at=NOW))


class FakeDocuments:
    def __init__(self) -> None:
        self.uploads = 0
        self.lists = 0
        self.deleted: list[UUID] = []

    async def delete(self, owner_id: UUID, document_id: UUID) -> None:
        self.deleted.append(document_id)

    async def upload(
        self, owner_id: UUID, raw_filename: str, source: BinaryIO
    ) -> tuple[Document, bool]:
        self.uploads += 1
        document = Document(
            id=uuid4(),
            owner_id=owner_id,
            filename=raw_filename,
            type=ContentType.PDF,
            size_bytes=1,
            file_hash="a" * 64,
            storage_key="internal/key",
            status=DocumentStatus.QUEUED,
            created_at=NOW,
            updated_at=NOW,
        )
        return document, True

    async def list_newest(
        self, owner_id: UUID, limit: int, cursor: str | None
    ) -> DocumentListResponse:
        self.lists += 1
        return DocumentListResponse(items=[], next_cursor=None, total=0)


class FakeChat:
    def __init__(self) -> None:
        self.questions: list[UUID] = []

    async def answer(
        self, user_id: UUID, *args: object, **kwargs: object
    ) -> AsyncGenerator[ChatText | ChatDone]:
        self.questions.append(user_id)
        yield ChatDone(session_id=uuid4(), message_id=uuid4(), refused=True, sources=[])


class FakeSession:
    async def close(self) -> None:
        pass


class GoodHealth:
    async def ping_database(self) -> None:
        pass

    async def ping_redis(self) -> None:
        pass


class World:
    """The app with fakes behind it, and clients that come from different addresses."""

    def __init__(self, *, timeout: float = 0.5) -> None:
        self.redis = FakeRedis()
        self.auth, self.documents, self.chat = FakeAuth(), FakeDocuments(), FakeChat()
        self.app = create_app()
        limiter = limiter_with(self.redis, LIMITS, timeout=timeout)
        overrides = self.app.dependency_overrides
        overrides[get_rate_limiter] = lambda: limiter
        overrides[get_auth_service] = lambda: self.auth
        overrides[get_document_service] = lambda: self.documents
        overrides[get_chat_service] = lambda: self.chat
        overrides[get_session] = FakeSession
        overrides[get_health_service] = lambda: HealthService(GoodHealth())
        self._clients: list[AsyncClient] = []

    def client(self, address: str = "198.51.100.1") -> AsyncClient:
        transport = ASGITransport(app=self.app, client=(address, 50000))
        client = AsyncClient(transport=transport, base_url="http://test/api/v1")
        self._clients.append(client)
        return client

    async def close(self) -> None:
        for client in self._clients:
            await client.aclose()


@pytest.fixture
async def world() -> AsyncGenerator[World]:
    world = World()
    yield world
    await world.close()


class RefusingLimiter:
    """Refuses every request, and remembers which rule asked."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, bool]] = []

    async def hit(self, rule: str, client: str, *, must_work: bool) -> None:
        self.asked.append((rule, must_work))
        raise RateLimitedError(7)


async def test_every_route_has_its_rule_and_the_rule_runs_before_everything_else() -> None:
    """A new route without a rule fails here. So does a route that gets a weaker rule.

    Each request has no login and no body. If it is still refused with 429 and not with 401
    or 422, the limit was checked first.
    """
    expected = {
        ("post", "/api/v1/auth/login"): LOGIN,
        ("post", "/api/v1/auth/register"): REGISTER,
        ("post", "/api/v1/auth/refresh"): REFRESH,
        ("get", "/api/v1/auth/me"): GENERAL,
        # The login with Google. A login is a login, whichever way: one counter. Switched
        # off, these answer 404, but only after the limit has been checked.
        ("get", "/api/v1/auth/providers"): GENERAL,
        ("post", "/api/v1/auth/google/nonce"): GOOGLE_NONCE,
        ("post", "/api/v1/auth/google"): LOGIN,
        ("post", "/api/v1/documents"): UPLOAD,
        ("get", "/api/v1/documents"): GENERAL,
        ("get", "/api/v1/documents/{document_id}"): GENERAL,
        ("delete", "/api/v1/documents/{document_id}"): DOCUMENT_DELETE,
        ("get", "/api/v1/documents/{document_id}/thumbnail"): GENERAL,
        ("get", "/api/v1/documents/{document_id}/video"): GENERAL,
        ("post", "/api/v1/chat"): CHAT,
        ("get", "/api/v1/chat/models"): GENERAL,
        ("get", "/api/v1/chat/agent"): GENERAL,
        ("get", "/api/v1/chat/sessions"): GENERAL,
        ("get", "/api/v1/chat/sessions/{session_id}"): GENERAL,
        ("get", "/api/v1/admin/summary"): GENERAL,
        ("get", "/api/v1/admin/costs/daily"): GENERAL,
        ("get", "/api/v1/admin/users"): GENERAL,
        ("get", "/api/v1/admin/documents"): GENERAL,
        ("get", "/api/v1/admin/cleanups"): GENERAL,
        ("get", "/api/v1/health"): None,  # must answer whatever happens
    }
    world = World()
    limiter = RefusingLimiter()
    world.app.dependency_overrides[get_rate_limiter] = lambda: limiter
    client = world.client()
    # The list of routes as the app itself publishes it.
    operations = {
        (method, path)
        for path, methods in world.app.openapi()["paths"].items()
        for method in methods
    }
    assert operations == expected.keys()

    for (method, path), rule in expected.items():
        limiter.asked.clear()
        url = path.removeprefix("/api/v1").format(document_id=uuid4(), session_id=uuid4())

        response = await client.request(method, url)

        if rule is None:
            assert (response.status_code, limiter.asked) == (200, []), path
        else:
            # Only a route that changes nothing may go on without its counter.
            assert rule.must_work is (method != "get"), (method, path)
            assert response.status_code == 429, (method, path)
            assert response.headers["Retry-After"] == "7"
            assert limiter.asked == [(rule.name, rule.must_work)], (method, path)
    await world.close()
    assert (world.auth.users_loaded, world.auth.logins, world.auth.refreshes) == (0, [], 0)


def test_strict_rules_refuse_without_redis_and_the_general_one_does_not() -> None:
    strict = (LOGIN, REGISTER, GOOGLE_NONCE, REFRESH, CHAT, UPLOAD, DOCUMENT_DELETE)
    assert [rule.must_work for rule in strict] == [True] * 7
    assert GENERAL.must_work is False
    # Nobody is logged in at a login, a registration or a refresh: only the address can count.
    assert (LOGIN.by, REGISTER.by, REFRESH.by) == ("address", "address", "address")
    assert GOOGLE_NONCE.by == "address"
    assert GOOGLE_NONCE.name not in (LOGIN.name, REGISTER.name)  # a counter of its own
    assert (CHAT.by, UPLOAD.by, GENERAL.by) == ("user", "user", "user")
    assert DOCUMENT_DELETE.by == "user"
    # A counter of its own: reading the list does not use it up, and it does not stop reading.
    assert DOCUMENT_DELETE.name not in (GENERAL.name, UPLOAD.name)
    assert REFRESH.name == GENERAL.name  # one counter and one limit, two ways to fail


async def test_too_many_logins_from_one_address_are_refused_before_the_password_is_checked(
    world: World,
) -> None:
    here, elsewhere = world.client("198.51.100.1"), world.client("198.51.100.2")
    for number in range(2):
        response = await here.post("/auth/login", json=login_of(f"user{number}@example.com"))
        assert response.status_code == 401

    refused = await here.post("/auth/login", json=login_of("user2@example.com"))
    other = await elsewhere.post("/auth/login", json=login_of("user2@example.com"))

    assert refused.status_code == 429
    assert refused.headers["Retry-After"] == "60"
    assert refused.json() == {
        "code": "rate_limited",
        "message": "Too many requests. Please try again in 60 seconds.",
        "request_id": refused.headers["X-Request-ID"],
    }
    assert other.status_code == 401  # another address has its own counter
    assert world.auth.logins == ["user0@example.com", "user1@example.com", "user2@example.com"]


async def test_logins_to_one_account_are_counted_together_from_all_addresses(
    world: World,
) -> None:
    # The same account each time: the login looks it up in lowercase.
    spellings = ["anna@example.com", "ANNA@example.com", "Anna@Example.COM"]
    for number, email in enumerate(spellings):
        client = world.client(f"203.0.113.{number}")
        assert (await client.post("/auth/login", json=login_of(email))).status_code == 401

    new_address = world.client("203.0.113.99")
    refused = await new_address.post("/auth/login", json=login_of("anna@example.com"))
    other_account = await new_address.post("/auth/login", json=login_of("ben@example.com"))

    assert refused.status_code == 429
    assert refused.headers["Retry-After"] == "900"
    assert refused.json()["code"] == "rate_limited"
    assert other_account.status_code == 401
    assert world.auth.logins == ["anna@example.com"] * 3 + ["ben@example.com"]


async def test_login_that_its_address_stops_does_not_use_up_the_attempts_of_the_account(
    world: World,
) -> None:
    attacker, anna = world.client("198.51.100.66"), world.client("203.0.113.5")
    for _ in range(6):  # 2 pass, 4 are stopped by the limit of the address
        await attacker.post("/auth/login", json=login_of("anna@example.com"))

    response = await anna.post("/auth/login", json=login_of("anna@example.com"))

    assert response.status_code == 401  # the third attempt for this account, so not refused
    assert len(world.auth.logins) == 3


async def test_too_many_new_accounts_from_one_address_are_refused(world: World) -> None:
    client = world.client()
    for _ in range(2):
        assert (await client.post("/auth/register", json=NEW_ACCOUNT)).status_code == 201

    refused = await client.post("/auth/register", json=NEW_ACCOUNT)

    assert (refused.status_code, refused.headers["Retry-After"]) == (429, "3600")
    assert world.auth.registrations == 2


async def test_each_user_has_a_counter_of_their_own_even_from_one_address(world: World) -> None:
    client = world.client()
    for _ in range(2):
        response = await client.post("/chat", json={"question": "Why?"}, headers=token_of(ANNA))
        assert response.status_code == 200

    refused = await client.post("/chat", json={"question": "Why?"}, headers=token_of(ANNA))
    other = await client.post("/chat", json={"question": "Why?"}, headers=token_of(BEN))

    assert (refused.status_code, refused.json()["code"]) == (429, "rate_limited")
    assert other.status_code == 200
    # The refused question reached nothing: no user was loaded, and nothing was answered.
    assert world.auth.users_loaded == 3
    assert world.chat.questions == [ANNA, ANNA, BEN]


async def test_user_keeps_their_counter_at_another_address(world: World) -> None:
    for number in range(2):
        client = world.client(f"203.0.113.{number}")
        await client.post("/chat", json={"question": "Why?"}, headers=token_of(ANNA))

    refused = await world.client("203.0.113.50").post(
        "/chat", json={"question": "Why?"}, headers=token_of(ANNA)
    )

    assert refused.status_code == 429


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Authorization": "Bearer nonsense"},
        token_of(ANNA, TokenType.REFRESH),  # signed by us, but not for this
    ],
)
async def test_request_without_a_good_login_counts_for_its_address_and_stays_refused(
    world: World, headers: dict[str, str]
) -> None:
    client = world.client()
    for _ in range(2):
        response = await client.post("/chat", json={"question": "Why?"}, headers=headers)
        assert (response.status_code, response.json()["code"]) == (401, "not_authenticated")

    third = await client.post("/chat", json={"question": "Why?"}, headers=headers)
    logged_in = await client.post("/chat", json={"question": "Why?"}, headers=token_of(ANNA))

    assert third.status_code == 429
    assert logged_in.status_code == 200  # the counter of the user, not of the address
    assert world.chat.questions == [ANNA]


async def test_too_many_uploads_are_refused_before_the_file_is_looked_at(world: World) -> None:
    client = world.client()
    for _ in range(2):
        response = await client.post("/documents", files=FILE, headers=token_of(ANNA))
        assert response.status_code == 201

    refused = await client.post("/documents", files=FILE, headers=token_of(ANNA))

    assert (refused.status_code, refused.headers["Retry-After"]) == (429, "3600")
    assert world.documents.uploads == 2
    assert world.auth.users_loaded == 2


async def test_too_many_deletions_are_refused_before_anything_is_deleted(world: World) -> None:
    client = world.client()
    for _ in range(2):
        response = await client.delete(f"/documents/{uuid4()}", headers=token_of(ANNA))
        assert response.status_code == 204

    refused = await client.delete(f"/documents/{uuid4()}", headers=token_of(ANNA))
    other = await client.delete(f"/documents/{uuid4()}", headers=token_of(BEN))

    assert (refused.status_code, refused.headers["Retry-After"]) == (429, "60")
    assert refused.json()["code"] == "rate_limited"
    assert other.status_code == 204  # each user has a counter of their own
    assert len(world.documents.deleted) == 3
    # Reading is counted elsewhere, so it still works.
    assert (await client.get("/documents", headers=token_of(ANNA))).status_code == 200


async def test_everything_else_shares_one_counter_that_is_not_the_one_of_the_questions(
    world: World,
) -> None:
    client = world.client()
    anna = token_of(ANNA)
    assert (await client.get("/documents", headers=anna)).status_code == 200
    assert (await client.get("/auth/me", headers=anna)).status_code == 200
    assert (await client.get("/documents", headers=anna)).status_code == 200

    refused = await client.get("/auth/me", headers=anna)
    question = await client.post("/chat", json={"question": "Why?"}, headers=anna)

    assert (refused.status_code, refused.headers["Retry-After"]) == (429, "60")
    assert question.status_code == 200


async def test_window_ends_and_the_user_may_ask_again(world: World) -> None:
    client = world.client()
    for _ in range(3):
        await client.post("/chat", json={"question": "Why?"}, headers=token_of(ANNA))
    world.redis.later(45.2)
    waiting = await client.post("/chat", json={"question": "Why?"}, headers=token_of(ANNA))
    assert (waiting.status_code, waiting.headers["Retry-After"]) == (429, "15")

    world.redis.later(15)

    again = await client.post("/chat", json={"question": "Why?"}, headers=token_of(ANNA))
    assert again.status_code == 200


@pytest.mark.parametrize("hangs", [False, True])
async def test_without_redis_nobody_can_log_in_register_ask_or_upload(hangs: bool) -> None:
    world = World(timeout=0.05)
    world.redis.hangs = hangs
    world.redis.problem = None if hangs else RedisConnectionError("Connection refused")
    client = world.client()
    anna = token_of(ANNA)

    answers = [
        await client.post("/auth/login", json=login_of("anna@example.com")),
        await client.post("/auth/register", json=NEW_ACCOUNT),
        await client.post("/auth/refresh", json={"refresh_token": "any"}),
        await client.post("/chat", json={"question": "Why?"}, headers=anna),
        await client.post("/documents", files=FILE, headers=anna),
        await client.delete(f"/documents/{uuid4()}", headers=anna),
    ]
    await world.close()

    for answer in answers:
        assert answer.status_code == 503
        assert answer.json() == {
            "code": "rate_limit_unavailable",
            "message": "DocuMind is not available right now. Please try again in a moment.",
            "request_id": answer.headers["X-Request-ID"],
        }
        assert "Retry-After" not in answer.headers
    # Nothing behind the limit was reached: no password, no account, no user, no model.
    assert (world.auth.logins, world.auth.registrations, world.auth.users_loaded) == ([], 0, 0)
    assert (world.chat.questions, world.documents.uploads, world.auth.refreshes) == ([], 0, 0)
    assert world.documents.deleted == []


async def test_without_redis_reading_still_works_and_still_needs_a_login(world: World) -> None:
    world.redis.problem = RedisConnectionError("Connection refused")
    client = world.client()

    mine = await client.get("/documents", headers=token_of(ANNA))
    me = await client.get("/auth/me", headers=token_of(ANNA))
    nobody = await client.get("/documents")
    bad_token = await client.get("/documents", headers={"Authorization": "Bearer nonsense"})

    assert (mine.status_code, me.status_code) == (200, 200)
    assert (nobody.status_code, bad_token.status_code) == (401, 401)
    assert me.json()["id"] == str(ANNA)
    assert world.documents.lists == 1  # only for the request with a good login
    assert world.redis.calls == 4  # every request tried to count


async def test_health_is_never_counted_and_answers_without_redis(world: World) -> None:
    world.redis.problem = RedisConnectionError("Connection refused")
    client = world.client()

    answers = [await client.get("/health") for _ in range(10)]

    assert {answer.status_code for answer in answers} == {200}
    assert world.redis.calls == 0


async def test_switched_off_nothing_is_counted_and_no_limiter_is_needed() -> None:
    """The setting of all other tests: RATE_LIMIT_ENABLED=false in tests/conftest.py."""
    assert get_settings().rate_limit_enabled is False
    world = World()
    del world.app.dependency_overrides[get_rate_limiter]
    client = world.client()

    answers = [await client.get("/documents", headers=token_of(ANNA)) for _ in range(10)]
    await world.close()

    assert {answer.status_code for answer in answers} == {200}
    assert world.redis.calls == 0


@pytest.mark.parametrize("enabled", [True, False])
async def test_startup_builds_the_limiter_only_if_it_is_switched_on(
    monkeypatch: pytest.MonkeyPatch, enabled: bool
) -> None:
    settings = Settings(_env_file=None, rate_limit_enabled=enabled)
    monkeypatch.setattr("app.main.get_settings", lambda: settings)
    app = create_app()

    async with app.router.lifespan_context(app):  # nothing connects yet
        limiter = app.state.rate_limiter

    assert isinstance(limiter, RateLimiter) if enabled else limiter is None


def test_limits_are_on_by_default_with_the_approved_numbers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in list(Settings.model_fields):
        if name.startswith("rate_limit"):
            monkeypatch.delenv(name.upper(), raising=False)
    settings = Settings(_env_file=None)

    assert settings.rate_limit_enabled is True
    assert settings.rate_limit_timeout_seconds == 0.5
    assert limits_of(settings) == {
        "login": Limit(5, 60),
        "login_account": Limit(10, 900),
        "register": Limit(3, 3600),
        "google_nonce": Limit(30, 60),
        "chat": Limit(20, 60),
        "upload": Limit(10, 3600),
        "document_delete": Limit(30, 60),
        "general": Limit(120, 60),
    }
    assert limits_of(settings).keys() == LIMITS.keys()  # no rule without a limit


@pytest.mark.parametrize("value", ["5", "five/60", "0/60", "5/0", "[5, 60]", ""])
def test_limit_in_the_environment_that_is_not_times_and_seconds_stops_the_app(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv("RATE_LIMIT_CHAT", value)

    with pytest.raises(ValueError, match="rate_limit_chat"):
        Settings(_env_file=None)


async def test_new_access_tokens_are_counted_for_the_address_and_refused_over_the_limit(
    world: World,
) -> None:
    client = world.client()
    for _ in range(3):
        response = await client.post("/auth/refresh", json={"refresh_token": "any"})
        assert response.status_code == 200

    # A login in the header changes nothing: this route knows only the address.
    refused = await client.post(
        "/auth/refresh", json={"refresh_token": "any"}, headers=token_of(ANNA)
    )
    elsewhere = await world.client("203.0.113.9").post(
        "/auth/refresh", json={"refresh_token": "any"}
    )

    assert (refused.status_code, refused.headers["Retry-After"]) == (429, "60")
    assert elsewhere.status_code == 200
    assert world.auth.refreshes == 4
