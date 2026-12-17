"""User accounts."""

from enum import StrEnum

from sqlalchemy import CheckConstraint, String, UniqueConstraint, true
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, TimestampMixin, enum_type


class UserRole(StrEnum):
    USER = "user"
    ADMIN = "admin"


class User(IdMixin, TimestampMixin, Base):
    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("email"),
        # Otherwise A@x.com and a@x.com could be two accounts.
        CheckConstraint("email = lower(email)", name="email_lowercase"),
        CheckConstraint("full_name <> ''", name="full_name_not_empty"),
    )

    email: Mapped[str] = mapped_column(String(320))
    # None for accounts from before we asked for it.
    full_name: Mapped[str | None] = mapped_column(String(100))
    password_hash: Mapped[str] = mapped_column(String(255))  # never the password itself
    role: Mapped[UserRole] = mapped_column(
        enum_type(UserRole, "role"), default=UserRole.USER, server_default=UserRole.USER.value
    )
    is_active: Mapped[bool] = mapped_column(default=True, server_default=true())
