"""Remembers which saved answer fits a question, for one hour.

Redis holds only a pointer: the ID of an answer that is already in PostgreSQL. The text and
its sources are read from there, with the ID of the user in the query. So no text of a
document or of a chat is ever copied into Redis, and a wrong key could still not show a
user the answer of somebody else.

Nothing is ever deleted from this cache. Everything that decides an answer is part of the
key: the user, the question, the valid index of each ready document, the models, the prompt
and the search settings. If one of them changes, the key changes, and the old entry is never
asked for again. It expires by itself.

The cache may only save work. If Redis does not answer, every method acts as if nothing was
stored, and the question is answered in the normal way.
"""

import asyncio
import hashlib
import json
from collections.abc import Mapping, Sequence
from uuid import UUID

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.logging import get_logger

logger = get_logger(__name__)

# Part of every key. Change it if the way an answer is made changes in the code alone, for
# example the check of the citations. Then no older answer is found any more.
CACHE_VERSION = 1
# What Redis can do to us: an error, no connection, no answer in time, a strange value.
_PROBLEMS = (RedisError, OSError, TimeoutError, ValueError)


def normalize(question: str) -> str:
    """Two questions that differ only in their spaces and line breaks are the same one."""
    return " ".join(question.split())


class AnswerCache:
    def __init__(
        self, redis: Redis, *, ttl_seconds: int, timeout: float, prefix: str = "answer"
    ) -> None:
        self._redis = redis
        self._ttl_seconds = ttl_seconds
        self._timeout = timeout  # seconds that we wait for Redis
        self._prefix = prefix

    def key(
        self,
        user_id: UUID,
        question: str,
        *,
        indexes: Sequence[UUID],
        settings: Mapping[str, str | int],
    ) -> str:
        """The key for this question of this user about exactly these documents.

        `indexes` names the valid index of each ready document. A document that is added,
        removed or indexed again changes this list, and with it the key.
        The question is hashed: nobody who can list the keys of Redis can read it.
        """
        parts = {
            "version": CACHE_VERSION,
            "user": str(user_id),
            "question": normalize(question),
            "indexes": sorted(str(index) for index in indexes),
            "settings": dict(sorted(settings.items())),
        }
        # JSON keeps the parts apart: no text of one part can run into the next one.
        text = json.dumps(parts, ensure_ascii=False, sort_keys=True)
        digest = hashlib.sha256(text.encode()).hexdigest()
        # The user is also readable in the key, so that the keys of one user can be found.
        return f"{self._prefix}:{user_id}:{digest}"

    async def get(self, key: str) -> UUID | None:
        """The ID of the saved answer, or None. Never raises."""
        try:
            async with asyncio.timeout(self._timeout):
                value = await self._redis.get(key)
            if value is None:
                return None
            return UUID(value.decode() if isinstance(value, bytes) else str(value))
        except _PROBLEMS as error:
            logger.warning("answer_cache_unavailable", step="get", error_type=type(error).__name__)
            return None

    async def put(self, key: str, message_id: UUID) -> None:
        """Remember the answer for the time to live. Never raises."""
        try:
            async with asyncio.timeout(self._timeout):
                await self._redis.set(key, str(message_id), ex=self._ttl_seconds)
        except _PROBLEMS as error:
            logger.warning("answer_cache_unavailable", step="put", error_type=type(error).__name__)
