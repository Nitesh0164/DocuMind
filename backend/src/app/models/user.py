"""User accounts."""

from enum import StrEnum

from sqlalchemy import CheckConstraint, String, UniqueConstraint, true
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, TimestampMixin, enum_type


class UserRole(StrEnum):
    USER = "user"
    ADMIN = "admin"
    # One account that many visitors of a demo share. It can read and ask, but it cannot
    # upload or delete, and each login sees only its own chats (see ChatSession.visitor_id).
    DEMO = "demo"


class User(IdMixin, TimestampMixin, Base):
    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("email"),
        # One Google account is one DocuMind account. Many rows may have none (NULL).
        UniqueConstraint("google_sub"),
        # Otherwise A@x.com and a@x.com could be two accounts.
        CheckConstraint("email = lower(email)", name="email_lowercase"),
        CheckConstraint("full_name <> ''", name="full_name_not_empty"),
        CheckConstraint("google_sub <> ''", name="google_sub_not_empty"),
        # An account without any way to log in would be lost for ever.
        CheckConstraint(
            "password_hash IS NOT NULL OR google_sub IS NOT NULL", name="has_login_method"
        ),
    )

    email: Mapped[str] = mapped_column(String(320))
    # None for accounts from before we asked for it.
    full_name: Mapped[str | None] = mapped_column(String(100))
    # Never the password itself. None: the account was made with Google and has no password.
    password_hash: Mapped[str | None] = mapped_column(String(255))
    # The "sub" of the Google account: a number that Google never changes and never gives to
    # anybody else. The email is not used to find the account, because it can change and can
    # be given to another person. None: the account is not connected with Google.
    google_sub: Mapped[str | None] = mapped_column(String(255))
    role: Mapped[UserRole] = mapped_column(
        enum_type(UserRole, "role"), default=UserRole.USER, server_default=UserRole.USER.value
    )
    is_active: Mapped[bool] = mapped_column(default=True, server_default=true())
