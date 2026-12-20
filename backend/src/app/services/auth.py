"""Registration, login and tokens."""

from datetime import timedelta
from http import HTTPStatus
from typing import Protocol
from uuid import UUID

from pydantic import SecretStr

from app.core.config import Settings
from app.core.exceptions import AppError, AuthenticationError
from app.core.logging import get_logger
from app.core.security import (
    UNKNOWN_USER_HASH,
    InvalidTokenError,
    TokenType,
    create_token,
    decode_token,
    hash_password,
    verify_password,
)
from app.models import User, UserRole
from app.repositories.user import DuplicateEmailError
from app.schemas.auth import AccessTokenResponse, TokenPairResponse

logger = get_logger(__name__)


class EmailTakenError(AppError):
    status_code = HTTPStatus.CONFLICT
    code = "email_taken"


class InvalidCredentialsError(AuthenticationError):
    code = "invalid_credentials"


class UserStore(Protocol):
    """What the service needs. UserRepository fits, and so does a fake in tests."""

    async def get_by_id(self, user_id: UUID) -> User | None: ...

    async def get_by_email(self, email: str) -> User | None: ...

    async def add(self, user: User) -> None: ...


class Transaction(Protocol):
    """Saves everything or nothing. SQLAlchemy's AsyncSession fits."""

    async def commit(self) -> None: ...


class AuthService:
    def __init__(self, users: UserStore, transaction: Transaction, settings: Settings) -> None:
        self._users = users
        self._transaction = transaction
        self._secret = settings.jwt_secret
        self._access_lifetime = timedelta(minutes=settings.access_token_minutes)
        self._refresh_lifetime = timedelta(days=settings.refresh_token_days)

    async def register(self, full_name: str, email: str, password: SecretStr) -> User:
        if await self._users.get_by_email(email):
            raise EmailTakenError("This email is already registered")
        user = User(
            full_name=full_name,
            email=email,
            password_hash=await hash_password(password),
            role=UserRole.USER,
        )
        try:
            await self._users.add(user)
        except DuplicateEmailError:
            # Someone registered the same email after the check above.
            raise EmailTakenError("This email is already registered") from None
        await self._transaction.commit()
        logger.info("user_registered", user_id=str(user.id))
        return user

    async def login(self, email: str, password: SecretStr) -> TokenPairResponse:
        user = await self._users.get_by_email(email)
        # Always check a hash, and give one answer for every kind of failure. Otherwise
        # the time or the message would reveal which emails have an account.
        # An account that was made with Google has no password. It is treated like an
        # unknown email: the same check, the same time and the same answer.
        known_hash = user.password_hash if user else None
        password_ok = await verify_password(password, known_hash or UNKNOWN_USER_HASH)
        if user is None or known_hash is None or not password_ok or not user.is_active:
            logger.warning("login_failed", user_id=str(user.id) if user else None)
            raise InvalidCredentialsError("Email or password is incorrect")

        logger.info("login_succeeded", user_id=str(user.id))
        return self.tokens_for(user)

    def tokens_for(self, user: User) -> TokenPairResponse:
        """The two tokens of a user who has just proved who they are: with a password here,
        or with Google in GoogleAuthService. Both logins end in exactly the same tokens."""
        refresh_token = create_token(
            user.id, TokenType.REFRESH, lifetime=self._refresh_lifetime, secret=self._secret
        )
        return TokenPairResponse(
            refresh_token=refresh_token, **self._new_access_token(user).model_dump()
        )

    async def refresh(self, refresh_token: str) -> AccessTokenResponse:
        """Trade a refresh token for a new access token.

        There is no new refresh token, so a stolen one cannot be renewed forever.
        """
        user = await self.get_user_for_token(refresh_token, TokenType.REFRESH)
        return self._new_access_token(user)

    async def get_user_for_token(self, token: str, token_type: TokenType) -> User:
        """Return the token's user. A deleted or deactivated user is refused at once."""
        try:
            user_id = decode_token(token, token_type, secret=self._secret)
        except InvalidTokenError:
            raise AuthenticationError("Invalid or expired token") from None
        user = await self._users.get_by_id(user_id)
        if user is None or not user.is_active:
            raise AuthenticationError("Invalid or expired token")
        return user

    def _new_access_token(self, user: User) -> AccessTokenResponse:
        token = create_token(
            user.id, TokenType.ACCESS, lifetime=self._access_lifetime, secret=self._secret
        )
        return AccessTokenResponse(
            access_token=token, expires_in=int(self._access_lifetime.total_seconds())
        )
