"""Reads and writes conversations. It never commits: that is the service's decision."""

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ChatSession, Message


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
