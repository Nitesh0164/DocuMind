"""Log in or register with a Google account.

The order of the steps matters:

1. the token: everything in it is checked (signature, audience, issuer, dates, verified
   email, subject). Nothing else happens for a token that fails.
2. the nonce: it is used up, and only if the secret of the browser fits. From here on the
   same token can never be sent again.
3. the account: found by the number of the Google account, never by the email.

A Google account that we do not know gets a new account, but only if its email is free.
If the email belongs to an existing account, nothing is connected and nothing is changed:
the two could be different people.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from http import HTTPStatus
from typing import Protocol

from pydantic import TypeAdapter, ValidationError

from app.core.exceptions import AppError
from app.core.logging import get_logger
from app.models import User, UserRole
from app.repositories.user import DuplicateEmailError, DuplicateGoogleAccountError
from app.schemas.auth import FullName, TokenPairResponse
from app.services.auth import RegistrationClosedError
from app.services.google_identity import GoogleIdentity, GoogleTokenError
from app.services.google_nonce import IssuedNonce

logger = get_logger(__name__)

_FULL_NAME = TypeAdapter(FullName)


class GoogleAccountExistsError(AppError):
    """The email of the Google account already has an account here, with a password."""

    status_code = HTTPStatus.CONFLICT
    code = "account_exists"


class GoogleUserStore(Protocol):
    """What the service needs. UserRepository fits, and so does a fake in tests."""

    async def get_by_google_sub(self, google_sub: str) -> User | None: ...

    async def get_by_email(self, email: str) -> User | None: ...

    async def add(self, user: User) -> None: ...


class Transaction(Protocol):
    """Saves everything or nothing. SQLAlchemy's AsyncSession fits."""

    async def commit(self) -> None: ...

    async def rollback(self) -> None: ...


class TokenVerifier(Protocol):
    async def verify(self, token: str) -> GoogleIdentity: ...


class NonceStore(Protocol):
    async def issue(self) -> IssuedNonce: ...

    async def consume(self, nonce: str, secret: str) -> None: ...


class TokenIssuer(Protocol):
    """Makes our own access and refresh tokens. AuthService fits."""

    def tokens_for(self, user: User) -> TokenPairResponse: ...


@dataclass(frozen=True)
class GoogleSignIn:
    """The two parts that live as long as the app does. Built once, at startup."""

    verifier: TokenVerifier
    nonces: NonceStore


def _name_of(identity: GoogleIdentity) -> str | None:
    """The name from Google, if it passes the rules of our registration form. A name that
    does not is left out: the account is still made, and shows the email instead."""
    if identity.name is None:
        return None
    try:
        return _FULL_NAME.validate_python(identity.name)
    except ValidationError:
        return None


class GoogleAuthService:
    def __init__(
        self,
        users: GoogleUserStore,
        transaction: Transaction,
        google: GoogleSignIn,
        tokens: TokenIssuer,
        *,
        registration_enabled: bool = True,
    ) -> None:
        self._users = users
        self._transaction = transaction
        self._verifier = google.verifier
        self._nonces = google.nonces
        self._tokens = tokens
        self._registration_enabled = registration_enabled

    async def start(self) -> IssuedNonce:
        """The first step of every login with Google. Raises GoogleUnavailableError."""
        return await self._nonces.issue()

    async def login(
        self,
        credential: str,
        secret: str,
        *,
        before_new_account: Callable[[], Awaitable[None]],
    ) -> TokenPairResponse:
        """Trade a token of Google for our own tokens: the same as after a password login.

        `secret` is the one that start() gave to this browser. `before_new_account` runs
        only if a new account is about to be made, and may refuse it by raising: the route
        counts new accounts for an address there, like for the registration form.

        Raises GoogleTokenError, GoogleEmailNotVerifiedError, GoogleNonceError,
        GoogleAccountExistsError, RegistrationClosedError or GoogleUnavailableError.
        """
        identity = await self._verifier.verify(credential)
        # Only now: a token that Google did not sign for us must not be able to use up
        # the nonce of somebody else.
        await self._nonces.consume(identity.nonce, secret)

        user = await self._users.get_by_google_sub(identity.subject)
        if user is None:
            user = await self._register(identity, before_new_account)
        if not user.is_active:
            logger.warning("google_login_failed", reason="inactive", user_id=str(user.id))
            raise GoogleTokenError("The sign-in with Google did not work. Try again.")
        logger.info("google_login_succeeded", user_id=str(user.id))
        return self._tokens.tokens_for(user)

    async def _register(
        self, identity: GoogleIdentity, before_new_account: Callable[[], Awaitable[None]]
    ) -> User:
        if not self._registration_enabled:
            # A first login with Google would make an account, so it is a registration.
            # Accounts that are connected with Google already never come here. Refused
            # before the email is looked up: the answer must not say which emails exist.
            logger.warning("google_login_failed", reason="registration_closed")
            raise RegistrationClosedError
        taken = await self._users.get_by_email(identity.email)
        if taken is not None:
            if taken.google_sub != identity.subject:
                raise _email_has_account()
            # Saved between our two questions: the caller found no account for this
            # Google account a moment ago. It is the same Google account, in another tab
            # or on another device. That request has made the account, and this one logs
            # in to it. Found by the email, but accepted only for the number of Google.
            return taken
        await before_new_account()
        user = User(
            email=identity.email,
            full_name=_name_of(identity),
            password_hash=None,  # this account can only be opened with Google
            google_sub=identity.subject,
            role=UserRole.USER,  # never taken from the token
        )
        try:
            await self._users.add(user)
        except (DuplicateEmailError, DuplicateGoogleAccountError):
            # Somebody saved a row after both of our checks. The database has refused
            # ours, so there is still one account and not two.
            await self._transaction.rollback()
            winner = await self._users.get_by_google_sub(identity.subject)
            if winner is None:
                # Another account took the email: a registration with a password.
                raise _email_has_account() from None
            # The same Google account, at the same moment in another tab or on another
            # device. That request has made the account, and this one logs in to it.
            return winner
        await self._transaction.commit()
        logger.info("google_user_registered", user_id=str(user.id))
        return user


def _email_has_account() -> GoogleAccountExistsError:
    # No user_id here: we do not know that it is the same person.
    logger.warning("google_login_failed", reason="email_has_account")
    return GoogleAccountExistsError(
        "An account with this email already exists. Log in with your email and password."
    )
