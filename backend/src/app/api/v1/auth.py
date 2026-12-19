"""Registration, login and the current user: /api/v1/auth/..."""

from http import HTTPStatus
from typing import Any

from fastapi import APIRouter, Depends, Response

from app.api.dependencies import AuthServiceDep, CurrentUser
from app.api.rate_limits import (
    GENERAL,
    LOGIN,
    REFRESH,
    REGISTER,
    RateLimiterDep,
    count_login_attempt,
)
from app.models import User
from app.schemas.auth import (
    AccessTokenResponse,
    LoginRequest,
    RefreshRequest,
    RegisterRequest,
    TokenPairResponse,
)
from app.schemas.error import ErrorResponse
from app.schemas.user import UserResponse


def errors(*statuses: HTTPStatus) -> dict[int | str, dict[str, Any]]:
    """Show our error shape in the API docs instead of FastAPI's own."""
    return {status.value: {"model": ErrorResponse} for status in statuses}


# Every route has a rate limit, so every route can answer 429. See app/api/rate_limits.py.
RATE_LIMITED = errors(HTTPStatus.TOO_MANY_REQUESTS)

router = APIRouter(prefix="/auth", tags=["auth"], responses=RATE_LIMITED)


@router.post(
    "/register",
    status_code=HTTPStatus.CREATED,
    response_model=UserResponse,
    dependencies=[Depends(REGISTER)],
    responses=errors(
        HTTPStatus.CONFLICT, HTTPStatus.UNPROCESSABLE_ENTITY, HTTPStatus.SERVICE_UNAVAILABLE
    ),
)
async def register(body: RegisterRequest, service: AuthServiceDep) -> User:
    return await service.register(
        full_name=body.full_name, email=body.email, password=body.password
    )


@router.post(
    "/login",
    dependencies=[Depends(LOGIN)],
    responses=errors(
        HTTPStatus.UNAUTHORIZED, HTTPStatus.UNPROCESSABLE_ENTITY, HTTPStatus.SERVICE_UNAVAILABLE
    ),
)
async def login(
    body: LoginRequest, response: Response, service: AuthServiceDep, limiter: RateLimiterDep
) -> TokenPairResponse:
    """Log in. At most 5 attempts a minute from one address, and 10 in 15 minutes for one
    account. After that you get a 429, and `Retry-After` says how many seconds to wait."""
    # Before the password is checked: hashing it is slow on purpose. And only after LOGIN
    # has passed, so one address cannot use up the attempts of many accounts at once.
    await count_login_attempt(limiter, body.email)
    response.headers["Cache-Control"] = "no-store"  # nobody may keep a copy of the tokens
    return await service.login(body.email, body.password)


@router.post(
    "/refresh",
    dependencies=[Depends(REFRESH)],
    responses=errors(
        HTTPStatus.UNAUTHORIZED, HTTPStatus.UNPROCESSABLE_ENTITY, HTTPStatus.SERVICE_UNAVAILABLE
    ),
)
async def refresh(
    body: RefreshRequest, response: Response, service: AuthServiceDep
) -> AccessTokenResponse:
    response.headers["Cache-Control"] = "no-store"
    return await service.refresh(body.refresh_token.get_secret_value())


@router.get(
    "/me",
    response_model=UserResponse,
    dependencies=[Depends(GENERAL)],
    responses=errors(HTTPStatus.UNAUTHORIZED),
)
async def me(user: CurrentUser) -> User:
    """Return the account that the access token belongs to."""
    return user
