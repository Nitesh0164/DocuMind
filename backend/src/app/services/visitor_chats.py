"""Removes the chats of logins to a demo account that have ended.

A demo account is shared by many people. Each login to it gets a random number, and its
chats are saved under that number (see ChatSession.visitor_id), so no login sees the
chats of another. When a login has ended, nobody can open its chats any more. They are
removed here, by the worker, so that the questions of visitors do not stay for ever.
"""

from datetime import UTC, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.logging import get_logger
from app.repositories.chat import ChatRepository

logger = get_logger(__name__)


class VisitorChats:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def remove_ended(self, token_lifetime: timedelta) -> int:
        """Remove the chats that no token can open any more. Returns how many.

        A chat was last used at the earliest when its login began, and the tokens of a
        login work for `token_lifetime` at most. So a chat that nobody has used for that
        long belongs to a login whose tokens have all expired.
        """
        unused_since = datetime.now(UTC) - token_lifetime
        async with self._session_factory() as session:
            removed = await ChatRepository(session).delete_of_visitors(unused_since=unused_since)
            await session.commit()
        if removed:
            logger.info("visitor_chats_removed", count=removed)
        return removed
