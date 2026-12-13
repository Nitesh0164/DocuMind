"""Shared building blocks for all database models."""

from datetime import datetime
from enum import StrEnum
from uuid import UUID, uuid4

from sqlalchemy import DateTime, Enum, MetaData, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# Gives every constraint and index a predictable name, e.g. "uq_users_email".
# A migration needs the name to remove or change a constraint later.
_NAMING_CONVENTION = {
    "pk": "pk_%(table_name)s",
    "fk": "fk_%(table_name)s_%(column_0_N_name)s_%(referred_table_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
}


class Base(DeclarativeBase):
    """Parent of every model. `Base.metadata` is the list of all tables."""

    metadata = MetaData(naming_convention=_NAMING_CONVENTION)

    # Store every datetime with its time zone.
    type_annotation_map = {datetime: DateTime(timezone=True)}

    # Read values the database fills in (such as updated_at) back right away. Reading
    # them later, on first access, is not possible in async code.
    __mapper_args__ = {"eager_defaults": True}


class IdMixin:
    """A random ID, created in Python, so it is known before the row is saved."""

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)


class CreatedAtMixin:
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class TimestampMixin(CreatedAtMixin):
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


def enum_type(enum_class: type[StrEnum], name: str) -> Enum:
    """Store an enum as text, with a database rule that allows only its values.

    `name` becomes part of the rule's name, e.g. "role" -> "ck_users_role".
    """
    return Enum(
        enum_class,
        name=name,
        native_enum=False,  # text, not a PostgreSQL ENUM, which is awkward to change
        create_constraint=True,
        length=20,
        # Store "admin" (the value), not "ADMIN" (the Python name).
        values_callable=lambda members: [member.value for member in members],
    )
