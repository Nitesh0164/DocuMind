"""Middleware: code that wraps every request."""

import re
import time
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
