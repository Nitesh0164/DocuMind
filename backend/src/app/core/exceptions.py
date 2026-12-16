"""Central error handling: every error leaves the API as an ErrorResponse."""

from collections.abc import Mapping
from http import HTTPStatus

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException
from structlog.contextvars import get_contextvars

from app.schemas.error import ErrorResponse


class AppError(Exception):
    """Base class for errors our own code raises on purpose.

    Services raise a subclass and never deal with HTTP responses themselves.
    The message is sent to the user, so it must not contain internal details.
    """

    status_code: int = HTTPStatus.BAD_REQUEST
    code: str = "bad_request"
    headers: Mapping[str, str] | None = None

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class AuthenticationError(AppError):
    """We do not know who is calling."""

    status_code = HTTPStatus.UNAUTHORIZED
    code = "not_authenticated"
    headers = {"WWW-Authenticate": "Bearer"}  # the HTTP standard requires it


class PermissionDeniedError(AppError):
    """We know who is calling, but they may not do this."""

    status_code = HTTPStatus.FORBIDDEN
    code = "permission_denied"


def build_error(code: str, message: str) -> ErrorResponse:
    """The request_id was stored by RequestContextMiddleware."""
    return ErrorResponse(
        code=code, message=message, request_id=str(get_contextvars().get("request_id", ""))
    )


def build_error_response(
    status_code: int, code: str, message: str, headers: Mapping[str, str] | None = None
) -> JSONResponse:
    return JSONResponse(
        build_error(code, message).model_dump(), status_code=status_code, headers=headers
    )


def register_exception_handlers(app: FastAPI) -> None:
    """Teach the app how to answer each kind of error.

    Unexpected crashes are not listed here: RequestContextMiddleware catches them.
    """

    @app.exception_handler(AppError)
    async def handle_app_error(_: Request, exc: AppError) -> JSONResponse:
        return build_error_response(exc.status_code, exc.code, exc.message, exc.headers)

    @app.exception_handler(HTTPException)
    async def handle_http_exception(_: Request, exc: HTTPException) -> JSONResponse:
        # Raised by the framework, for example for an unknown path (404).
        # "Not Found" -> "not_found"
        code = HTTPStatus(exc.status_code).phrase.lower().replace(" ", "_").replace("-", "_")
        # The headers matter: a 405 must list the allowed methods.
        return build_error_response(exc.status_code, code, str(exc.detail), exc.headers)

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        # error["input"] is left out on purpose: it could be a password.
        problems = [
            f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}"
            for error in exc.errors()
        ]
        return build_error_response(
            HTTPStatus.UNPROCESSABLE_ENTITY, "validation_error", "; ".join(problems)
        )
