"""Middleware: code that wraps every request."""

import re
import time
from collections.abc import Mapping
from http import HTTPStatus
from uuid import uuid4

from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send
from structlog.contextvars import bound_contextvars

from app.core.exceptions import build_error_response
from app.core.logging import get_logger

REQUEST_ID_HEADER = "X-Request-ID"
_SAFE_REQUEST_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")

logger = get_logger(__name__)


def resolve_request_id(received: str | None) -> str:
    """Keep the caller's ID if it is short and simple, otherwise create one.

    Callers control this header, so an unchecked value could fill the logs with junk.
    """
    if received and _SAFE_REQUEST_ID.fullmatch(received):
        return received
    return uuid4().hex


class RequestContextMiddleware:
    """Give each request an ID, log its result, and turn crashes into a clean 500.

    This is plain ASGI: `scope` describes the request, and the app answers by
    calling `send` with messages. Wrapping `send` lets us see and change the answer
    without holding back a streamed one.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":  # startup and shutdown events, websockets
            await self.app(scope, receive, send)
            return

        request_id = resolve_request_id(Headers(scope=scope).get(REQUEST_ID_HEADER))
        started_at = time.perf_counter()
        status: int | None = None  # None until the answer starts

        async def send_with_request_id(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                MutableHeaders(scope=message)[REQUEST_ID_HEADER] = request_id
            await send(message)

        # Every log line written inside this block carries the request_id.
        with bound_contextvars(request_id=request_id):
            try:
                await self.app(scope, receive, send_with_request_id)
            except Exception:
                logger.exception("unhandled_error")
                if status is not None:
                    # Part of the answer is already sent, so it cannot be replaced.
                    # Raising makes the server cut the connection.
                    raise
                response = build_error_response(
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                    "internal_error",
                    "Something went wrong. Please try again later.",
                )
                await response(scope, receive, send_with_request_id)
            finally:
                logger.info(
                    "request_finished",
                    method=scope["method"],
                    path=scope["path"],  # without the query string, which can hold tokens
                    status=status,
                    duration_ms=round((time.perf_counter() - started_at) * 1000, 1),
                )


class _BodyTooLargeError(Exception):
    """Stops the code that is reading the body."""


class BodySizeLimitMiddleware:
    """Refuse a request body that is too large, before it fills the memory or the disk.

    The size that the client claims is checked first, and the bytes are counted as well,
    because a client may leave the size out.
    """

    def __init__(self, app: ASGIApp, default_limit: int, limits_by_path: Mapping[str, int]) -> None:
        self.app = app
        self._default_limit = default_limit
        self._limits_by_path = limits_by_path

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        limit = self._limits_by_path.get(scope["path"], self._default_limit)
        too_large = build_error_response(
            HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "request_too_large", "The request is too large"
        )
        claimed = Headers(scope=scope).get("content-length", "")
        if claimed.isdecimal() and int(claimed) > limit:
            await too_large(scope, receive, send)
            return

        received = 0
        exceeded = False
        answer_started = False

        async def counting_receive() -> Message:
            nonlocal received, exceeded
            message = await receive()
            received += len(message.get("body", b""))
            if received > limit:
                exceeded = True
                raise _BodyTooLargeError
            return message

        async def send_unless_exceeded(message: Message) -> None:
            nonlocal answer_started
            # FastAPI turns our error into an answer of its own. We send a better one below.
            if exceeded and not answer_started:
                return
            answer_started = True
            await send(message)

        try:
            await self.app(scope, counting_receive, send_unless_exceeded)
        except Exception:  # ours can be wrapped in an ExceptionGroup
            if not exceeded or answer_started:
                raise
        if exceeded and not answer_started:
            await too_large(scope, receive, send)


# For every answer of the API. It sends data, never a page, so a browser that is tricked
# into showing an answer as a page may load nothing, run nothing and be framed by nobody.
_API_CSP = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
# Only for the page of the API docs. It is Swagger UI: its script and its style come from
# a CDN, it starts with a script in the page itself, and it calls the API from the browser.
_DOCS_CSP = (
    "default-src 'none'; "
    "script-src https://cdn.jsdelivr.net 'unsafe-inline'; "
    "style-src https://cdn.jsdelivr.net 'unsafe-inline'; "
    "img-src 'self' data: https://fastapi.tiangolo.com; "
    "font-src data:; "
    "connect-src 'self'; "
    "frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
)
_SECURITY_HEADERS = {
    # The browser must take the type that we say, and never guess one from the bytes.
    "X-Content-Type-Options": "nosniff",
    # For old browsers. New ones read frame-ancestors above.
    "X-Frame-Options": "DENY",
    # A link in an answer must not tell another site where the user came from.
    "Referrer-Policy": "no-referrer",
    # Another site may not load an answer as its own picture, script or video.
    "Cross-Origin-Resource-Policy": "same-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}
# One year. Only sent if HSTS_ENABLED is on: a browser that has seen it refuses plain HTTP
# for this host from then on, which would lock a developer out of http://localhost.
_HSTS = "max-age=31536000; includeSubDomains"


class SecurityHeadersMiddleware:
    """Add the security headers to every answer, also to errors and to streams.

    It is the outermost middleware, so it also sees the answers that the other ones write
    themselves: a 500 after a crash, a 413, and the answer to a CORS preflight.
    """

    def __init__(self, app: ASGIApp, *, hsts: bool, docs_path: str | None) -> None:
        """`docs_path` is the page of the API docs, or None if there is none."""
        self.app = app
        self._hsts = hsts
        self._docs_path = docs_path

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        is_docs = self._docs_path is not None and scope["path"] == self._docs_path

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in _SECURITY_HEADERS.items():
                    headers[name] = value
                headers["Content-Security-Policy"] = _DOCS_CSP if is_docs else _API_CSP
                if self._hsts:
                    headers["Strict-Transport-Security"] = _HSTS
                # Answers hold private data. A route that knows better has said so itself.
                if "Cache-Control" not in headers:
                    headers["Cache-Control"] = "no-store"
            await send(message)

        await self.app(scope, receive, send_with_headers)
