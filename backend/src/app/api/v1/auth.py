"""Registration, login and the current user: /api/v1/auth/..."""

from http import HTTPStatus
from typing import Any

from fastapi import APIRouter, Response

from app.api.dependencies import AuthServiceDep, CurrentUser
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

router = APIRouter(prefix="/auth", tags=["auth"])


def errors(*statuses: HTTPStatus) -> dict[int | str, dict[str, Any]]:
    """Show our error shape in the API docs instead of FastAPI's own."""
    return {status.value: {"model": ErrorResponse} for status in statuses}


@router.post(
    "/register",
    status_code=HTTPStatus.CREATED,
    response_model=UserResponse,
    responses=errors(HTTPStatus.CONFLICT, HTTPStatus.UNPROCESSABLE_ENTITY),
)
async def register(body: RegisterRequest, service: AuthServiceDep) -> User:
    return await service.register(
        full_name=body.full_name, email=body.email, password=body.password
    )


@router.post("/login", responses=errors(HTTPStatus.UNAUTHORIZED, HTTPStatus.UNPROCESSABLE_ENTITY))
async def login(
    body: LoginRequest, response: Response, service: AuthServiceDep
) -> TokenPairResponse:
    response.headers["Cache-Control"] = "no-store"  # nobody may keep a copy of the tokens
    return await service.login(body.email, body.password)


@router.post("/refresh", responses=errors(HTTPStatus.UNAUTHORIZED, HTTPStatus.UNPROCESSABLE_ENTITY))
async def refresh(
    body: RefreshRequest, response: Response, service: AuthServiceDep
) -> AccessTokenResponse:
    response.headers["Cache-Control"] = "no-store"
    return await service.refresh(body.refresh_token.get_secret_value())


@router.get("/me", response_model=UserResponse, responses=errors(HTTPStatus.UNAUTHORIZED))
async def me(user: CurrentUser) -> User:
    """Return the account that the access token belongs to."""
    return user
