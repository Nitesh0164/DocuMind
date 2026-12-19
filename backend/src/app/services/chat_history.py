"""Reads saved conversations, page by page. Needs neither OpenAI nor ChromaDB.

A cursor says where the next page starts. Page numbers would not work here: a new question
moves its conversation to the top, so others would appear twice or be skipped.
"""

import base64
from datetime import UTC, datetime
from http import HTTPStatus
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.exceptions import AppError
from app.models import ChatSession, Message, MessageRole
from app.repositories.chat import ChatRepository
from app.schemas.chat import (
    ChatHistoryResponse,
    ChatSessionListResponse,
    ChatSessionResponse,
    MessageResponse,
)
from app.services.agent.report_tool import GenerateReport
from app.services.chat import ChatNotFoundError

REPORT_TOOL = GenerateReport.name


class InvalidCursorError(AppError):
    status_code = HTTPStatus.UNPROCESSABLE_ENTITY
    code = "invalid_cursor"

    def __init__(self) -> None:
        super().__init__("This cursor is not valid. Start again without it.")


def encode_cursor(chat: ChatSession) -> str:
    """Base64 is not a protection. It only tells clients: pass it back, do not read it."""
    value = f"{chat.updated_at.astimezone(UTC).isoformat()}|{chat.id}"
    return base64.urlsafe_b64encode(value.encode()).decode().rstrip("=")


def decode_cursor(cursor: str) -> tuple[datetime, UUID]:
    try:
        padding = "=" * (-len(cursor) % 4)
        value = base64.urlsafe_b64decode(cursor + padding).decode()
        moment, _, chat_id = value.partition("|")
        updated_at = datetime.fromisoformat(moment)
        if updated_at.tzinfo is not UTC:  # everything else was not made by us
            raise InvalidCursorError
        return updated_at, UUID(chat_id)
    except ValueError:
        raise InvalidCursorError from None


def is_report(message: Message) -> bool:
    """A report is an answer whose report step has worked. That step ends the run, so
    the saved content is what it wrote. No column of its own is needed for this."""
    return any(
        step.get("tool") == REPORT_TOOL and step.get("ok") is True for step in message.steps or []
    )


def to_response(message: Message) -> MessageResponse:
    return MessageResponse(
        id=message.id,
        role=message.role,
        content=message.content,
        sources=message.sources,
        # The same rule as when it was answered: without a source, it is a refusal.
        refused=message.role is MessageRole.ASSISTANT and not message.sources,
        model=message.model,
        steps=message.steps,
        report=is_report(message),
        text_removed=message.text_removed,
        created_at=message.created_at,
    )


class ChatHistoryService:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def list_sessions(
        self, user_id: UUID, limit: int, cursor: str | None
    ) -> ChatSessionListResponse:
        after = None if cursor is None else decode_cursor(cursor)
        async with self._session_factory() as session:
            # One more than needed, to know if there is another page.
            found = await ChatRepository(session).list_sessions(user_id, limit + 1, after=after)
        page = found[:limit]
        return ChatSessionListResponse(
            items=[ChatSessionResponse.model_validate(chat) for chat in page],
            next_cursor=encode_cursor(page[-1]) if len(found) > limit else None,
        )

    async def get_session(
        self, user_id: UUID, session_id: UUID, limit: int, cursor: UUID | None
    ) -> ChatHistoryResponse:
        """Raises ChatNotFoundError or InvalidCursorError.

        Here the cursor is the ID of a message. Its sequence stays secret, because that
        number counts the messages of all users.
        """
        async with self._session_factory() as session:
            repository = ChatRepository(session)
            chat = await repository.get(user_id, session_id)
            if chat is None:
                raise ChatNotFoundError
            before = None
            if cursor is not None:
                before = await repository.find_sequence(user_id, session_id, cursor)
                if before is None:
                    raise InvalidCursorError
            found = await repository.list_messages(user_id, session_id, limit + 1, before=before)
        page = found[:limit]
        return ChatHistoryResponse(
            **ChatSessionResponse.model_validate(chat).model_dump(),
            messages=[to_response(message) for message in reversed(page)],
            next_cursor=str(page[-1].id) if len(found) > limit else None,
        )
