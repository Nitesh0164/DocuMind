"""Reads saved conversations, page by page. Needs neither OpenAI nor ChromaDB.

A cursor says where the next page starts. Page numbers would not work here: a new question
moves its conversation to the top, so others would appear twice or be skipped.
"""

from collections.abc import Collection
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import Message, MessageRole
from app.repositories.chat import ChatRepository
from app.repositories.document import DocumentRepository
from app.schemas.chat import (
    ChatHistoryResponse,
    ChatSessionListResponse,
    ChatSessionResponse,
    MessageResponse,
)
from app.services.agent.report_tool import GenerateReport
from app.services.chat import ChatNotFoundError
from app.services.cursors import InvalidCursorError, decode_cursor, encode_cursor

REPORT_TOOL = GenerateReport.name


def is_report(message: Message) -> bool:
    """A report is an answer whose report step has worked. That step ends the run, so
    the saved content is what it wrote. No column of its own is needed for this."""
    return any(
        step.get("tool") == REPORT_TOOL and step.get("ok") is True for step in message.steps or []
    )


def cited_documents(message: Message) -> list[UUID]:
    """The documents that the sources of a message name, each once, in their order.
    A source from the web names none."""
    cited: dict[UUID, None] = {}
    for source in message.sources:
        try:
            cited[UUID(str(source.get("document_id")))] = None
        except ValueError:
            continue
    return list(cited)


def to_response(message: Message, existing: Collection[UUID]) -> MessageResponse:
    """`existing`: the cited documents that the user still has."""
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
        deleted_documents=[one for one in cited_documents(message) if one not in existing],
        created_at=message.created_at,
    )


class ChatHistoryService:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def list_sessions(
        self, user_id: UUID, limit: int, cursor: str | None, *, visitor_id: UUID | None = None
    ) -> ChatSessionListResponse:
        """`visitor_id` is the login of a demo account. It gets only its own conversations."""
        after = None if cursor is None else decode_cursor(cursor)
        async with self._session_factory() as session:
            # One more than needed, to know if there is another page.
            found = await ChatRepository(session).list_sessions(
                user_id, limit + 1, visitor_id=visitor_id, after=after
            )
        page = found[:limit]
        return ChatSessionListResponse(
            items=[ChatSessionResponse.model_validate(chat) for chat in page],
            next_cursor=(
                encode_cursor(page[-1].updated_at, page[-1].id) if len(found) > limit else None
            ),
        )

    async def get_session(
        self,
        user_id: UUID,
        session_id: UUID,
        limit: int,
        cursor: UUID | None,
        *,
        visitor_id: UUID | None = None,
    ) -> ChatHistoryResponse:
        """Raises ChatNotFoundError or InvalidCursorError.

        Here the cursor is the ID of a message. Its sequence stays secret, because that
        number counts the messages of all users. A conversation of another login of the
        same demo account does not exist for this one: the same error as for a wrong ID.
        """
        async with self._session_factory() as session:
            repository = ChatRepository(session)
            chat = await repository.get(user_id, session_id, visitor_id=visitor_id)
            if chat is None:
                raise ChatNotFoundError
            before = None
            if cursor is not None:
                before = await repository.find_sequence(
                    user_id, session_id, cursor, visitor_id=visitor_id
                )
                if before is None:
                    raise InvalidCursorError
            found = await repository.list_messages(
                user_id, session_id, limit + 1, visitor_id=visitor_id, before=before
            )
            page = found[:limit]
            # One question for the whole page. Filtered by the owner, like every question
            # about documents: a document of somebody else counts as deleted here.
            cited = {one for message in page for one in cited_documents(message)}
            existing = await DocumentRepository(session).list_existing(user_id, cited)
        return ChatHistoryResponse(
            **ChatSessionResponse.model_validate(chat).model_dump(),
            messages=[to_response(message, existing) for message in reversed(page)],
            next_cursor=str(page[-1].id) if len(found) > limit else None,
        )
