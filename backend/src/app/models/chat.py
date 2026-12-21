"""Conversations and their messages."""

from enum import StrEnum
from typing import Any
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ForeignKey,
    Identity,
    Index,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CreatedAtMixin, IdMixin, TimestampMixin, enum_type


class MessageRole(StrEnum):
    USER = "user"
    ASSISTANT = "assistant"


class ChatSession(IdMixin, TimestampMixin, Base):
    __tablename__ = "chat_sessions"
    # Serves "my conversations, latest first".
    __table_args__ = (Index(None, "user_id", "updated_at"),)

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    # NULL for every normal account. A demo account is shared by many people, so each of
    # its logins gets a random number, and a chat belongs to the login that started it.
    # Nobody else can list or open it, although the user is the same.
    visitor_id: Mapped[UUID | None]
    title: Mapped[str] = mapped_column(String(200))


class Message(IdMixin, CreatedAtMixin, Base):
    __tablename__ = "messages"
    __table_args__ = (
        UniqueConstraint("session_id", "sequence"),
        CheckConstraint("jsonb_typeof(steps) = 'array'", name="steps_is_list"),
    )

    session_id: Mapped[UUID] = mapped_column(ForeignKey("chat_sessions.id", ondelete="CASCADE"))
    # Sort by this, not by created_at: rows saved in one transaction get the same time.
    # The database counts up for the whole table, so numbers in one chat have gaps.
    sequence: Mapped[int] = mapped_column(BigInteger, Identity(always=True))
    role: Mapped[MessageRole] = mapped_column(enum_type(MessageRole, "role"))
    content: Mapped[str] = mapped_column(Text)
    # Citations as they were when answered. They stay even if the document is deleted.
    sources: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb")
    )
    model: Mapped[str | None] = mapped_column(String(100))  # answers only
    # The tools that the agent used for this answer, as the user saw them. NULL for every
    # question, and for every answer that was written without the agent. An empty list is
    # an answer of the agent that needed no tool.
    # none_as_null: Python's None is stored as NULL, not as the JSON value "null".
    steps: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB(none_as_null=True))
    # True if the citation check took text without a source out of the end of this answer.
    # The content is what stayed. The page says so, because the answer may be incomplete.
    text_removed: Mapped[bool] = mapped_column(default=False, server_default=text("false"))
