"""Reads and writes conversations. It never commits: that is the service's decision."""

from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import ColumnElement, CursorResult, delete, func, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ChatSession, Message, MessageRole


def owned_by(user_id: UUID, visitor_id: UUID | None) -> tuple[ColumnElement[bool], ...]:
    """The conversations that one login may see.

    A normal account has no visitor: all its conversations are its own. A demo account is
    shared, so a login sees only the conversations that it has started itself. Every
    method below that reads or locks a conversation asks for `visitor_id` by name, so no
    caller can leave it out by accident.
    """
    same_visitor = (
        ChatSession.visitor_id.is_(None)
        if visitor_id is None
        else ChatSession.visitor_id == visitor_id
    )
    return ChatSession.user_id == user_id, same_visitor


class ChatRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def exists(self, user_id: UUID, session_id: UUID, *, visitor_id: UUID | None) -> bool:
        found = await self._session.scalar(
            select(ChatSession.id).where(
                *owned_by(user_id, visitor_id), ChatSession.id == session_id
            )
        )
        return found is not None

    async def get(
        self, user_id: UUID, session_id: UUID, *, visitor_id: UUID | None
    ) -> ChatSession | None:
        return await self._session.scalar(
            select(ChatSession).where(*owned_by(user_id, visitor_id), ChatSession.id == session_id)
        )

    async def list_sessions(
        self,
        user_id: UUID,
        limit: int,
        *,
        visitor_id: UUID | None,
        after: tuple[datetime, UUID] | None,
    ) -> Sequence[ChatSession]:
        """The last used ones first. `after` is updated_at and ID of the last one known."""
        query = select(ChatSession).where(*owned_by(user_id, visitor_id))
        if after is not None:
            # Compares the time, and the ID only if the times are equal.
            query = query.where(tuple_(ChatSession.updated_at, ChatSession.id) < after)
        newest_first = (ChatSession.updated_at.desc(), ChatSession.id.desc())
        return (await self._session.scalars(query.order_by(*newest_first).limit(limit))).all()

    async def find_sequence(
        self, user_id: UUID, session_id: UUID, message_id: UUID, *, visitor_id: UUID | None
    ) -> int | None:
        return await self._session.scalar(
            select(Message.sequence)
            .join(ChatSession, ChatSession.id == Message.session_id)
            .where(
                *owned_by(user_id, visitor_id),
                ChatSession.id == session_id,
                Message.id == message_id,
            )
        )

    async def list_messages(
        self,
        user_id: UUID,
        session_id: UUID,
        limit: int,
        *,
        visitor_id: UUID | None,
        before: int | None,
    ) -> Sequence[Message]:
        """The newest first. `before` is the sequence of the earliest one known."""
        query = (
            select(Message)
            .join(ChatSession, ChatSession.id == Message.session_id)
            .where(*owned_by(user_id, visitor_id), ChatSession.id == session_id)
        )
        if before is not None:
            query = query.where(Message.sequence < before)
        return (
            await self._session.scalars(query.order_by(Message.sequence.desc()).limit(limit))
        ).all()

    async def get_answer(self, user_id: UUID, message_id: UUID) -> Message | None:
        """An answer by its ID, but only out of a conversation of this user.

        Only for the answer cache, and on purpose without a visitor: the cache is found
        by the question and the documents, which all logins of a demo account share. The
        same question gets the same answer, and nothing says who asked it first.
        """
        return await self._session.scalar(
            select(Message)
            .join(ChatSession, ChatSession.id == Message.session_id)
            .where(
                ChatSession.user_id == user_id,
                Message.id == message_id,
                Message.role == MessageRole.ASSISTANT,
            )
        )

    async def lock(
        self, user_id: UUID, session_id: UUID, *, visitor_id: UUID | None
    ) -> ChatSession | None:
        """Others who want to write to this conversation wait until our transaction ends."""
        return await self._session.scalar(
            select(ChatSession)
            .where(*owned_by(user_id, visitor_id), ChatSession.id == session_id)
            .with_for_update()
        )

    async def delete_of_visitors(self, *, unused_since: datetime) -> int:
        """Remove the conversations of demo logins that nobody has used since then. Their
        messages go with them. Returns how many conversations were removed."""
        result = await self._session.execute(
            delete(ChatSession).where(
                ChatSession.visitor_id.is_not(None), ChatSession.updated_at < unused_since
            )
        )
        assert isinstance(result, CursorResult)  # noqa: S101 - true for every DELETE
        return result.rowcount

    async def add(self, chat: ChatSession) -> None:
        self._session.add(chat)
        await self._session.flush()

    async def add_messages(self, chat: ChatSession, question: Message, answer: Message) -> None:
        # One by one, because the database numbers the messages in the order they arrive.
        self._session.add(question)
        await self._session.flush()
        self._session.add(answer)
        chat.updated_at = func.now()  # the conversation itself did not change otherwise
        await self._session.flush()
