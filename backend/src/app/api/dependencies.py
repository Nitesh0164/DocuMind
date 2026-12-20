"""Builds what routes ask for with `Depends`: services, and the current user."""

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.exceptions import AuthenticationError, PermissionDeniedError
from app.core.security import TokenType
from app.models import User, UserRole
from app.repositories.health import HealthRepository
from app.repositories.user import UserRepository
from app.services.admin import AdminService
from app.services.auth import AuthService
from app.services.chat import ChatService
from app.services.chat_history import ChatHistoryService
from app.services.documents import DocumentService
from app.services.google_auth import GoogleAuthService, GoogleSignIn
from app.services.health import HealthService
from app.services.job_queue import JobQueue

# request.app.state is filled once, in the lifespan in app/main.py.


def get_health_service(request: Request) -> HealthService:
    state = request.app.state
    return HealthService(HealthRepository(state.engine, state.redis))


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    """One database session per request. Anything not committed is undone at the end."""
    async with request.app.state.session_factory() as session:
        yield session


def get_auth_service(session: Annotated[AsyncSession, Depends(get_session)]) -> AuthService:
    return AuthService(UserRepository(session), session, get_settings())


def get_google_client_id() -> str | None:
    """The public ID that the page needs for the button of Google. None: no such login."""
    settings = get_settings()
    return settings.google_client_id if settings.google_auth_enabled else None


def get_google_sign_in(request: Request) -> GoogleSignIn:
    """What the lifespan in app/main.py has built. Without GOOGLE_AUTH_ENABLED, the routes
    of the login with Google answer like a path that does not exist."""
    if not get_settings().google_auth_enabled:
        raise HTTPException(status_code=404)
    google: GoogleSignIn = request.app.state.google
    return google


def get_google_auth_service(
    google: Annotated[GoogleSignIn, Depends(get_google_sign_in)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> GoogleAuthService:
    users = UserRepository(session)
    # AuthService makes the tokens, so both ways to log in end in the same ones.
    return GoogleAuthService(users, session, google, AuthService(users, session, get_settings()))


def get_document_service(request: Request) -> DocumentService:
    state = request.app.state
    return DocumentService(
        state.session_factory, state.storage, JobQueue(state.redis), get_settings()
    )


def get_chat_service(request: Request) -> ChatService:
    service: ChatService = request.app.state.chat_service
    return service


def get_chat_history_service(request: Request) -> ChatHistoryService:
    return ChatHistoryService(request.app.state.session_factory)


def get_admin_service(request: Request) -> AdminService:
    return AdminService(request.app.state.session_factory)


HealthServiceDep = Annotated[HealthService, Depends(get_health_service)]
AdminServiceDep = Annotated[AdminService, Depends(get_admin_service)]
AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]
GoogleAuthServiceDep = Annotated[GoogleAuthService, Depends(get_google_auth_service)]
GoogleClientId = Annotated[str | None, Depends(get_google_client_id)]
DocumentServiceDep = Annotated[DocumentService, Depends(get_document_service)]
ChatServiceDep = Annotated[ChatService, Depends(get_chat_service)]
ChatHistoryServiceDep = Annotated[ChatHistoryService, Depends(get_chat_history_service)]

# Reads "Authorization: Bearer <token>" and adds the Authorize button to the API docs.
# auto_error=False: we raise our own error, in our own shape.
_bearer = HTTPBearer(auto_error=False)


async def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    service: AuthServiceDep,
) -> User:
    """Return the logged-in user, or stop the request with a 401."""
    if credentials is None:
        raise AuthenticationError("Not authenticated")
    return await service.get_user_for_token(credentials.credentials, TokenType.ACCESS)


CurrentUser = Annotated[User, Depends(get_current_user)]


async def get_uploading_user(
    user: CurrentUser, session: Annotated[AsyncSession, Depends(get_session)]
) -> User:
    """Return the logged-in user, and give their database connection back.

    Normally it is kept until the request ends. An upload can take minutes, so a few slow
    ones would leave no connection for anybody else.
    """
    await session.close()
    return user


UploadingUser = Annotated[User, Depends(get_uploading_user)]
ChatUser = UploadingUser  # writing an answer also takes a while


async def require_admin(user: CurrentUser) -> User:
    """Return the logged-in admin, or stop the request with a 403."""
    if user.role is not UserRole.ADMIN:
        raise PermissionDeniedError("Admin access required")
    return user


AdminUser = Annotated[User, Depends(require_admin)]
