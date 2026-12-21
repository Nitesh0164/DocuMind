"""Tests for the security headers and for CORS: every answer has the headers, also errors,
streams and files, and only the origins that are named may call the API from a browser."""

from collections.abc import AsyncGenerator
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient, Response

from app.api.dependencies import (
    get_chat_login,
    get_chat_service,
    get_current_user,
    get_document_service,
    get_health_service,
    get_session,
    get_uploading_user,
)
from app.api.rate_limits import get_rate_limiter
from app.core.config import Settings, check_origin
from app.core.rate_limit import RateLimitedError, RateLimitUnavailableError
from app.main import create_app
from app.models import User
from app.schemas.chat import ChatDone, ChatText
from app.services.auth import Login
from app.services.health import HealthService

USER_ID = uuid4()
FRONTEND = "https://app.example.com"
STRANGER = "https://evil.example.net"
API_CSP = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
ALWAYS = {
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "referrer-policy": "no-referrer",
    "cross-origin-resource-policy": "same-origin",
    "permissions-policy": "camera=(), microphone=(), geolocation=()",
}
CORS_HEADERS = (
    "access-control-allow-origin",
    "access-control-allow-credentials",
    "access-control-allow-methods",
    "access-control-allow-headers",
    "access-control-expose-headers",
)


class GoodHealth:
    async def ping_database(self) -> None:
        pass

    async def ping_redis(self) -> None:
        pass


class FakeChat:
    async def answer(self, *args: object, **kwargs: object) -> AsyncGenerator[ChatText | ChatDone]:
        yield ChatText(text="Cats sleep [1].")
        yield ChatDone(session_id=uuid4(), message_id=uuid4(), refused=False, sources=[])


class FakeDocuments:
    async def read_thumbnail(self, owner_id: UUID, document_id: UUID) -> bytes:
        return b"\xff\xd8\xff-a-small-picture"

    async def list_newest(self, owner_id: UUID, limit: int, cursor: str | None) -> object:
        raise RuntimeError("a crash that nobody expected")


class Limiter:
    """Refuses every request in the way that a test asks for."""

    def __init__(self, error: Exception) -> None:
        self.error = error
        self.asked = 0

    async def hit(self, rule: str, client: str, *, must_work: bool) -> None:
        self.asked += 1
        raise self.error


def app_with(monkeypatch: pytest.MonkeyPatch, **settings: object) -> FastAPI:
    """The app with these settings, and fakes where a database would be needed."""
    custom = Settings(_env_file=None, **settings)  # type: ignore[arg-type]
    monkeypatch.setattr("app.main.get_settings", lambda: custom)
    app = create_app()
    app.dependency_overrides[get_session] = lambda: None
    app.dependency_overrides[get_health_service] = lambda: HealthService(GoodHealth())
    return app


def logged_in(app: FastAPI) -> None:
    app.dependency_overrides[get_current_user] = lambda: User(id=USER_ID)
    app.dependency_overrides[get_uploading_user] = lambda: User(id=USER_ID)
    app.dependency_overrides[get_chat_login] = lambda: Login(User(id=USER_ID))
    app.dependency_overrides[get_chat_service] = FakeChat
    app.dependency_overrides[get_document_service] = FakeDocuments


def client_of(app: FastAPI) -> AsyncClient:
    # A crash must become an answer of the app, as it does behind a real server.
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    return AsyncClient(transport=transport, base_url="http://test/api/v1")


async def every_kind_of_answer(app: FastAPI, headers: dict[str, str]) -> dict[int, Response]:
    """One answer for each status that the API can give, by its status."""
    logged_in(app)
    async with client_of(app) as client:
        answers = [
            await client.get("/health", headers=headers),
            await client.get("/nothing-here", headers=headers),
            await client.delete("/documents", headers=headers),
            await client.post("/auth/login", json={"email": "no"}, headers=headers),
            await client.post("/auth/login", content=b"x" * 1_100_000, headers=headers),
            await client.get("/documents", headers=headers),  # the fake crashes
        ]
        del app.dependency_overrides[get_current_user]
        answers.append(await client.get("/auth/me", headers=headers))
        limiter = Limiter(RateLimitedError(30))
        app.dependency_overrides[get_rate_limiter] = lambda: limiter
        answers.append(await client.post("/chat", json={"question": "Why?"}, headers=headers))
        limiter.error = RateLimitUnavailableError()
        answers.append(await client.post("/chat", json={"question": "Why?"}, headers=headers))
    by_status = {answer.status_code: answer for answer in answers}
    assert sorted(by_status) == [200, 401, 404, 405, 413, 422, 429, 500, 503]
    return by_status


async def test_every_answer_has_the_security_headers_also_every_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    answers = await every_kind_of_answer(app_with(monkeypatch), {})

    for status, answer in answers.items():
        for name, value in ALWAYS.items():
            assert answer.headers[name] == value, (status, name)
        assert answer.headers["content-security-policy"] == API_CSP, status
        assert answer.headers["cache-control"] == "no-store", status
        # Not on plain HTTP, and not unless it is switched on.
        assert "strict-transport-security" not in answer.headers, status
        # Nobody asked from another origin, and no origin is allowed anyway.
        assert not any(name in answer.headers for name in CORS_HEADERS), status
    assert answers[429].headers["retry-after"] == "30"
    assert answers[500].json()["code"] == "internal_error"


async def test_stream_of_an_answer_keeps_its_events_and_gets_the_headers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = app_with(monkeypatch, cors_origins=FRONTEND)
    logged_in(app)

    async with client_of(app) as client:
        answer = await client.post("/chat", json={"question": "Why?"}, headers={"Origin": FRONTEND})

    assert answer.status_code == 200
    assert answer.headers["content-type"].startswith("text/event-stream")
    assert answer.text.count("event: text") == 1 and answer.text.count("event: done") == 1
    assert "Cats sleep [1]." in answer.text
    assert answer.headers["x-accel-buffering"] == "no"  # what the stream itself has set stays
    assert answer.headers["cache-control"] == "no-store"
    assert answer.headers["content-security-policy"] == API_CSP
    assert answer.headers["x-content-type-options"] == "nosniff"
    assert answer.headers["access-control-allow-origin"] == FRONTEND


async def test_file_keeps_its_bytes_and_its_own_cache_rule(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = app_with(monkeypatch, cors_origins=FRONTEND)
    logged_in(app)

    async with client_of(app) as client:
        answer = await client.get(f"/documents/{uuid4()}/thumbnail", headers={"Origin": FRONTEND})

    assert (answer.status_code, answer.content) == (200, b"\xff\xd8\xff-a-small-picture")
    assert answer.headers["content-type"] == "image/jpeg"
    assert answer.headers["cache-control"] == "private, no-store"  # the route's, not ours
    assert answer.headers["x-content-type-options"] == "nosniff"
    assert answer.headers.get_list("x-content-type-options") == ["nosniff"]  # and only once
    assert answer.headers["content-security-policy"] == API_CSP
    assert answer.headers["access-control-allow-origin"] == FRONTEND


@pytest.mark.parametrize("enabled", [True, False])
async def test_hsts_is_sent_only_if_it_is_switched_on(
    monkeypatch: pytest.MonkeyPatch, enabled: bool
) -> None:
    app = app_with(monkeypatch, hsts_enabled=enabled)

    async with client_of(app) as client:
        answers = [await client.get("/health"), await client.get("/documents")]  # 200 and 401

    for answer in answers:
        if enabled:
            assert answer.headers["strict-transport-security"] == (
                "max-age=31536000; includeSubDomains"
            )
        else:
            assert "strict-transport-security" not in answer.headers


def test_hsts_is_off_and_the_docs_are_on_unless_the_environment_says_so(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in ("HSTS_ENABLED", "API_DOCS_ENABLED", "CORS_ORIGINS"):
        monkeypatch.delenv(name, raising=False)
    settings = Settings(_env_file=None)

    assert (settings.hsts_enabled, settings.api_docs_enabled) == (False, True)
    assert settings.cors_origins == ()


async def test_only_the_page_of_the_docs_gets_the_weaker_policy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = app_with(monkeypatch)

    async with client_of(app) as client:
        docs = await client.get("/docs")
        others = [
            await client.get("/openapi.json"),
            await client.get("/docs/"),
            await client.get("/docs/anything"),
            await client.get("/docs/oauth2-redirect"),
            await client.get("/health"),
        ]
        old_page = await client.get("http://test/docs/oauth2-redirect")

    policy = docs.headers["content-security-policy"]
    assert docs.status_code == 200 and "swagger-ui" in docs.text
    assert "script-src https://cdn.jsdelivr.net 'unsafe-inline';" in policy
    assert "connect-src 'self';" in policy
    assert policy.startswith("default-src 'none';") and "frame-ancestors 'none'" in policy
    assert "*" not in policy and "unsafe-eval" not in policy
    for name, value in ALWAYS.items():
        assert docs.headers[name] == value
    for answer in others:
        assert answer.headers["content-security-policy"] == API_CSP, answer.url
    assert others[0].status_code == 200  # the description of the API is data, not a page
    assert old_page.status_code == 404  # FastAPI's second page with a script is gone


async def test_without_the_docs_no_path_gets_the_weaker_policy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = app_with(monkeypatch, api_docs_enabled=False)

    async with client_of(app) as client:
        answers = [await client.get(path) for path in ("/docs", "/openapi.json", "/redoc")]
        health = await client.get("/health")

    for answer in answers:
        assert answer.status_code == 404
        assert answer.headers["content-security-policy"] == API_CSP
    assert health.status_code == 200  # the API itself works as before


# From here on: CORS.


async def test_page_of_an_allowed_origin_may_read_answers_and_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = app_with(monkeypatch, cors_origins=f"{FRONTEND},http://localhost:5173")

    answers = await every_kind_of_answer(app, {"Origin": FRONTEND})

    for status, answer in answers.items():
        assert answer.headers["access-control-allow-origin"] == FRONTEND, status
        assert "Origin" in answer.headers["vary"], status  # a cache must not mix origins up
        exposed = answer.headers["access-control-expose-headers"]
        assert "Retry-After" in exposed and "X-Request-ID" in exposed, status
        # Never: the login is a header that the page sets, not a cookie of the browser.
        assert "access-control-allow-credentials" not in answer.headers, status
        assert answer.headers["content-security-policy"] == API_CSP, status
    assert answers[429].headers["retry-after"] == "30"


@pytest.mark.parametrize(
    "origin",
    [
        STRANGER,
        "http://app.example.com",  # the right host with the wrong scheme
        "https://app.example.com:8443",
        "https://app.example.com.evil.example.net",
        "https://evil-app.example.com",
        "null",
    ],
)
async def test_page_of_another_origin_gets_no_permission(
    monkeypatch: pytest.MonkeyPatch, origin: str
) -> None:
    app = app_with(monkeypatch, cors_origins=FRONTEND)

    answers = await every_kind_of_answer(app, {"Origin": origin})

    for status, answer in answers.items():
        # Without this header, the browser does not let the page read the answer. Starlette
        # still names the headers that an allowed page could read. That permits nothing.
        assert "access-control-allow-origin" not in answer.headers, status
        assert "access-control-allow-credentials" not in answer.headers, status


def preflight(
    origin: str, method: str = "POST", headers: str = "authorization,content-type"
) -> dict[str, str]:
    """What a browser asks before a request that a simple form could not send."""
    return {
        "Origin": origin,
        "Access-Control-Request-Method": method,
        "Access-Control-Request-Headers": headers,
    }


@pytest.mark.parametrize("path", ["/chat", "/documents", "/auth/login", "/auth/refresh"])
async def test_browser_may_ask_first_and_is_told_what_the_frontend_may_send(
    monkeypatch: pytest.MonkeyPatch, path: str
) -> None:
    app = app_with(monkeypatch, cors_origins=FRONTEND)
    limiter = Limiter(RateLimitedError(30))
    app.dependency_overrides[get_rate_limiter] = lambda: limiter

    async with client_of(app) as client:
        answer = await client.options(path, headers=preflight(FRONTEND))

    assert answer.status_code == 200
    assert answer.headers["access-control-allow-origin"] == FRONTEND
    assert answer.headers["access-control-allow-methods"] == "GET, POST"
    allowed = answer.headers["access-control-allow-headers"].lower()
    assert "authorization" in allowed and "content-type" in allowed
    assert answer.headers["access-control-max-age"] == "600"
    assert "access-control-allow-credentials" not in answer.headers
    assert answer.headers["content-security-policy"] == API_CSP
    # The question of the browser has no login, and it is not counted or refused for that.
    assert limiter.asked == 0


@pytest.mark.parametrize(
    "asked",
    [
        preflight(STRANGER),
        preflight(FRONTEND, method="DELETE"),
        preflight(FRONTEND, method="PUT"),
        preflight(FRONTEND, headers="authorization,x-forwarded-for"),
        preflight(FRONTEND, headers="cookie"),
    ],
)
async def test_browser_is_told_no_for_other_origins_methods_and_headers(
    monkeypatch: pytest.MonkeyPatch, asked: dict[str, str]
) -> None:
    app = app_with(monkeypatch, cors_origins=FRONTEND)

    async with client_of(app) as client:
        answer = await client.options("/chat", headers=asked)

    assert answer.status_code == 400
    if asked["Origin"] == STRANGER:
        assert "access-control-allow-origin" not in answer.headers
    assert answer.headers["content-security-policy"] == API_CSP


async def test_without_configured_origins_no_browser_question_is_answered(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = app_with(monkeypatch)

    async with client_of(app) as client:
        answer = await client.options("/chat", headers=preflight(FRONTEND))

    assert answer.status_code == 405  # the app knows no OPTIONS
    assert not any(name in answer.headers for name in CORS_HEADERS)


async def test_request_with_a_login_from_an_allowed_origin_works(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = app_with(monkeypatch, cors_origins=FRONTEND)
    logged_in(app)
    headers = {"Origin": FRONTEND, "Authorization": "Bearer a-token"}

    async with client_of(app) as client:
        answer = await client.get(f"/documents/{uuid4()}/thumbnail", headers=headers)

    assert answer.status_code == 200
    assert answer.headers["access-control-allow-origin"] == FRONTEND


@pytest.mark.parametrize(
    ("text", "origins"),
    [
        ("", ()),
        (" ", ()),
        ("https://app.example.com", ("https://app.example.com",)),
        (
            " https://app.example.com , http://localhost:5173,",
            ("https://app.example.com", "http://localhost:5173"),
        ),
        ("HTTPS://App.Example.COM", ("https://app.example.com",)),  # as a browser sends it
        ("http://127.0.0.1:5173", ("http://127.0.0.1:5173",)),
        ("http://[::1]:5173", ("http://[::1]:5173",)),
    ],
)
def test_origins_are_read_from_one_line(
    monkeypatch: pytest.MonkeyPatch, text: str, origins: tuple[str, ...]
) -> None:
    monkeypatch.setenv("CORS_ORIGINS", text)

    assert Settings(_env_file=None).cors_origins == origins


@pytest.mark.parametrize(
    "text",
    [
        "*",
        "https://app.example.com,*",
        "https://*.example.com",
        "https://*",
        "http://*:5173",
    ],
)
def test_wildcard_origin_stops_the_app(monkeypatch: pytest.MonkeyPatch, text: str) -> None:
    monkeypatch.setenv("CORS_ORIGINS", text)

    with pytest.raises(ValueError, match="name each origin"):
        Settings(_env_file=None)


@pytest.mark.parametrize(
    "origin",
    [
        "app.example.com",  # no scheme
        "//app.example.com",
        "ftp://app.example.com",
        "file:///C:/page.html",
        "null",
        "https://",
        "https://app.example.com/",  # a slash at the end never matches what a browser sends
        "https://app.example.com/app",
        "https://app.example.com?x=1",
        "https://app.example.com#top",
        "https://user:password@app.example.com",
        "https://app.example.com:443",
        "http://app.example.com:80",
        "https://app.example.com:port",
        "https://app.example.com:99999",
        "https://app.example.com https://b.example.com",  # a space is not a separator
    ],
)
def test_origin_that_a_browser_would_never_send_stops_the_app(
    monkeypatch: pytest.MonkeyPatch, origin: str
) -> None:
    with pytest.raises(ValueError, match="rigin"):
        check_origin(origin)
    monkeypatch.setenv("CORS_ORIGINS", f"https://good.example.com,{origin}")
    with pytest.raises(ValueError, match="cors_origins"):
        Settings(_env_file=None)
