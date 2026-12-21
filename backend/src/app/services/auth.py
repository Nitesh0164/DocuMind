"""Registration, login and tokens."""

from dataclasses import dataclass
from datetime import timedelta
from http import HTTPStatus
from typing import Protocol
from uuid import UUID, uuid4

from pydantic import SecretStr

from app.core.config import Settings
from app.core.exceptions import AppError, AuthenticationError, PermissionDeniedError
from app.core.logging import get_logger
from app.core.security import (
    UNKNOWN_USER_HASH,
    InvalidTokenError,
    TokenType,
    create_token,
    hash_password,
    read_token,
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


class RegistrationClosedError(PermissionDeniedError):
    """REGISTRATION_ENABLED is false: only the owner of the server makes accounts."""

    code = "registration_closed"

    def __init__(self) -> None:
        super().__init__("New accounts cannot be made on this server.")


class UnknownAccountError(Exception):
    """No account has this email."""


@dataclass(frozen=True)
class Login:
    """Who sent a request: the user, and for a shared demo account which of its logins."""

    user: User
    visitor_id: UUID | None = None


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
        self._registration_enabled = settings.registration_enabled
        self._secret = settings.jwt_secret
        self._access_lifetime = timedelta(minutes=settings.access_token_minutes)
        self._refresh_lifetime = timedelta(days=settings.refresh_token_days)

    async def register(self, full_name: str, email: str, password: SecretStr) -> User:
        """What the registration form does. Raises RegistrationClosedError or EmailTakenError."""
        if not self._registration_enabled:
            # Before the email is looked up: the answer must not say which emails exist.
            logger.warning("registration_refused", reason="closed")
            raise RegistrationClosedError
        return await self.create_account(full_name, email, password, UserRole.USER)

    async def create_account(
        self, full_name: str, email: str, password: SecretStr, role: UserRole
    ) -> User:
        """Make an account with any role. No route reaches this with a role other than
        "user": the others are made by the owner of the server, with `python -m app.manage`.
        Raises EmailTakenError."""
        if await self._users.get_by_email(email):
            raise EmailTakenError("This email is already registered")
        user = User(
            full_name=full_name,
            email=email,
            password_hash=await hash_password(password),
            role=role,
        )
        try:
            await self._users.add(user)
        except DuplicateEmailError:
            # Someone registered the same email after the check above.
            raise EmailTakenError("This email is already registered") from None
        await self._transaction.commit()
        logger.info("user_registered", user_id=str(user.id), role=role.value)
        return user

    async def set_password(self, email: str, password: SecretStr) -> User:
        """Give an account a new password. Only for the owner of the server: no route
        calls this. Tokens from before stay valid until they expire. Raises
        UnknownAccountError."""
        user = await self.find_account(email)
        user.password_hash = await hash_password(password)
        await self._transaction.commit()
        logger.info("password_changed", user_id=str(user.id))
        return user

    async def set_active(self, email: str, *, active: bool) -> User:
        """Close an account, or open it again. Only for the owner of the server. A closed
        account is refused at once, also with tokens from before. Raises
        UnknownAccountError."""
        user = await self.find_account(email)
        user.is_active = active
        await self._transaction.commit()
        logger.info("account_active_changed", user_id=str(user.id), active=active)
        return user

    async def find_account(self, email: str) -> User:
        """The account of an email, in lowercase. Raises UnknownAccountError."""
        user = await self._users.get_by_email(email)
        if user is None:
            raise UnknownAccountError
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
        or with Google in GoogleAuthService. Both logins end in exactly the same tokens.

        Every login to a demo account gets a new random number. It is written into both
        tokens, and the chats of this login are saved under it."""
        visitor_id = uuid4() if user.role is UserRole.DEMO else None
        refresh_token = create_token(
            user.id,
            TokenType.REFRESH,
            lifetime=self._refresh_lifetime,
            secret=self._secret,
            visitor_id=visitor_id,
        )
        return TokenPairResponse(
            refresh_token=refresh_token,
            **self._new_access_token(Login(user, visitor_id)).model_dump(),
        )

    async def refresh(self, refresh_token: str) -> AccessTokenResponse:
        """Trade a refresh token for a new access token.

        There is no new refresh token, so a stolen one cannot be renewed forever. The new
        access token belongs to the same login of a demo account as the refresh token.
        """
        return self._new_access_token(
            await self.get_login_for_token(refresh_token, TokenType.REFRESH)
        )

    async def get_user_for_token(self, token: str, token_type: TokenType) -> User:
        """Return the token's user. A deleted or deactivated user is refused at once."""
        return (await self.get_login_for_token(token, token_type)).user

    async def get_login_for_token(self, token: str, token_type: TokenType) -> Login:
        """Return the token's user and, for a demo account, which login it is."""
        try:
            claims = read_token(token, token_type, secret=self._secret)
        except InvalidTokenError:
            raise AuthenticationError("Invalid or expired token") from None
        user = await self._users.get_by_id(claims.user_id)
        if user is None or not user.is_active:
            raise AuthenticationError("Invalid or expired token")
        if user.role is not UserRole.DEMO:
            # The role may have changed since the token was made. A normal account has
            # one history, whatever its token says.
            return Login(user)
        if claims.visitor_id is None:
            # A token from before the account became a demo account. Without the number
            # its chats would be the chats of everybody, so it must log in again.
            logger.warning("token_refused", reason="demo_without_visitor", user_id=str(user.id))
            raise AuthenticationError("Invalid or expired token")
        return Login(user, claims.visitor_id)

    def _new_access_token(self, login: Login) -> AccessTokenResponse:
        token = create_token(
            login.user.id,
            TokenType.ACCESS,
            lifetime=self._access_lifetime,
            secret=self._secret,
            visitor_id=login.visitor_id,
        )
        return AccessTokenResponse(
            access_token=token, expires_in=int(self._access_lifetime.total_seconds())
        )
