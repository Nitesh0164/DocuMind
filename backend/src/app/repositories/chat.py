"""Reads and writes conversations. It never commits: that is the service's decision."""

from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ChatSession, Message, MessageRole


class ChatRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def exists(self, user_id: UUID, session_id: UUID) -> bool:
        found = await self._session.scalar(
            select(ChatSession.id).where(
                ChatSession.user_id == user_id, ChatSession.id == session_id
            )
        )
        return found is not None

    async def get(self, user_id: UUID, session_id: UUID) -> ChatSession | None:
        return await self._session.scalar(
            select(ChatSession).where(ChatSession.user_id == user_id, ChatSession.id == session_id)
        )

    async def list_sessions(
        self, user_id: UUID, limit: int, *, after: tuple[datetime, UUID] | None
    ) -> Sequence[ChatSession]:
        """The last used ones first. `after` is updated_at and ID of the last one known."""
        query = select(ChatSession).where(ChatSession.user_id == user_id)
        if after is not None:
            # Compares the time, and the ID only if the times are equal.
            query = query.where(tuple_(ChatSession.updated_at, ChatSession.id) < after)
        newest_first = (ChatSession.updated_at.desc(), ChatSession.id.desc())
        return (await self._session.scalars(query.order_by(*newest_first).limit(limit))).all()

    async def find_sequence(self, user_id: UUID, session_id: UUID, message_id: UUID) -> int | None:
        return await self._session.scalar(
            select(Message.sequence)
            .join(ChatSession, ChatSession.id == Message.session_id)
            .where(
                ChatSession.user_id == user_id,
                ChatSession.id == session_id,
                Message.id == message_id,
            )
        )

    async def list_messages(
        self, user_id: UUID, session_id: UUID, limit: int, *, before: int | None
    ) -> Sequence[Message]:
        """The newest first. `before` is the sequence of the earliest one known."""
        query = (
            select(Message)
            .join(ChatSession, ChatSession.id == Message.session_id)
            .where(ChatSession.user_id == user_id, ChatSession.id == session_id)
        )
        if before is not None:
            query = query.where(Message.sequence < before)
        return (
            await self._session.scalars(query.order_by(Message.sequence.desc()).limit(limit))
        ).all()

    async def get_answer(self, user_id: UUID, message_id: UUID) -> Message | None:
        """An answer by its ID, but only out of a conversation of this user."""
        return await self._session.scalar(
            select(Message)
            .join(ChatSession, ChatSession.id == Message.session_id)
            .where(
                ChatSession.user_id == user_id,
                Message.id == message_id,
                Message.role == MessageRole.ASSISTANT,
            )
        )

    async def lock(self, user_id: UUID, session_id: UUID) -> ChatSession | None:
        """Others who want to write to this conversation wait until our transaction ends."""
        return await self._session.scalar(
            select(ChatSession)
            .where(ChatSession.user_id == user_id, ChatSession.id == session_id)
            .with_for_update()
        )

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
