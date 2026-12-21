"""Registration, login and the current user: /api/v1/auth/..."""

from http import HTTPStatus
from typing import Any

from fastapi import APIRouter, Depends, Request, Response

from app.api.dependencies import (
    AuthServiceDep,
    CurrentUser,
    GoogleAuthServiceDep,
    GoogleClientId,
    RegistrationEnabled,
)
from app.api.rate_limits import (
    GENERAL,
    GOOGLE_NONCE,
    LOGIN,
    REFRESH,
    REGISTER,
    RateLimiterDep,
    count_login_attempt,
    count_new_account,
)
from app.models import User
from app.schemas.auth import (
    AccessTokenResponse,
    AuthProvidersResponse,
    GoogleLoginRequest,
    GoogleNonceResponse,
    GoogleProvider,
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
        HTTPStatus.FORBIDDEN,
        HTTPStatus.CONFLICT,
        HTTPStatus.UNPROCESSABLE_ENTITY,
        HTTPStatus.SERVICE_UNAVAILABLE,
    ),
)
async def register(body: RegisterRequest, service: AuthServiceDep) -> User:
    """Make an account. You get a 403 with the code `registration_closed` if this server
    does not accept new accounts."""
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


@router.get("/providers", dependencies=[Depends(GENERAL)])
async def providers(
    google_client_id: GoogleClientId, registration: RegistrationEnabled
) -> AuthProvidersResponse:
    """Which ways to log in exist besides email and password, and whether new accounts
    can be made. The login and registration pages ask this before they show the button
    of Google and the link to the registration."""
    google = GoogleProvider(client_id=google_client_id) if google_client_id else None
    return AuthProvidersResponse(google=google, registration=registration)


@router.post(
    "/google/nonce",
    dependencies=[Depends(GOOGLE_NONCE)],
    responses=errors(HTTPStatus.NOT_FOUND, HTTPStatus.SERVICE_UNAVAILABLE),
)
async def google_nonce(response: Response, service: GoogleAuthServiceDep) -> GoogleNonceResponse:
    """The first step of a login with Google. The page gives `nonce` to Google and keeps
    `secret` in memory. Both work once, and for `expires_in` seconds."""
    response.headers["Cache-Control"] = "no-store"  # nobody may keep a copy of the secret
    issued = await service.start()
    return GoogleNonceResponse(
        nonce=issued.nonce, secret=issued.secret, expires_in=issued.expires_in
    )


@router.post(
    "/google",
    dependencies=[Depends(LOGIN)],
    responses=errors(
        HTTPStatus.UNAUTHORIZED,
        HTTPStatus.FORBIDDEN,
        HTTPStatus.NOT_FOUND,
        HTTPStatus.CONFLICT,
        HTTPStatus.UNPROCESSABLE_ENTITY,
        HTTPStatus.SERVICE_UNAVAILABLE,
    ),
)
async def google_login(
    body: GoogleLoginRequest,
    request: Request,
    response: Response,
    service: GoogleAuthServiceDep,
    limiter: RateLimiterDep,
) -> TokenPairResponse:
    """Log in with the token that Google gave to the page, and the secret of that page.

    Answers with the same tokens as a password login. A Google account that is new here
    gets an account, which counts as a registration for the address. If its email already
    has an account, the answer is 409 and nothing is connected. If this server does not
    accept new accounts, a Google account that is new here gets a 403."""

    async def before_new_account() -> None:
        await count_new_account(limiter, request)

    response.headers["Cache-Control"] = "no-store"
    return await service.login(
        body.credential.get_secret_value(),
        body.secret.get_secret_value(),
        before_new_account=before_new_account,
    )
