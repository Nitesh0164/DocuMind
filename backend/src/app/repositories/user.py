"""Reads and writes users. It never commits: that is the service's decision."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import User


class DuplicateEmailError(Exception):
    """Another account already uses this email."""


class DuplicateGoogleAccountError(Exception):
    """Another account already belongs to this Google account."""


class UserRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_id(self, user_id: UUID) -> User | None:
        return await self._session.get(User, user_id)

    async def get_by_email(self, email: str) -> User | None:
        """Expects a lowercase email."""
        return await self._session.scalar(select(User).where(User.email == email))

    async def get_by_google_sub(self, google_sub: str) -> User | None:
        """The account of a Google account, found by the number that Google never changes."""
        return await self._session.scalar(select(User).where(User.google_sub == google_sub))

    async def add(self, user: User) -> None:
        """Send the INSERT. The database refuses an email or a Google account that is
        already taken. After that, the caller must roll back before it uses the session."""
        self._session.add(user)
        try:
            await self._session.flush()
        except IntegrityError as exc:
            if "uq_users_email" in str(exc.orig):
                # "from None" drops the original error, whose text contains the email.
                raise DuplicateEmailError from None
            if "uq_users_google_sub" in str(exc.orig):
                raise DuplicateGoogleAccountError from None
            raise
