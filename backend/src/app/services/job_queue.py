"""Tells the worker that a document is waiting.

Redis is only the messenger. PostgreSQL knows which documents are waiting, so a lost
message is no problem: the worker looks for them every minute.
"""

import asyncio
from uuid import UUID

from arq.connections import ArqRedis
from redis.exceptions import RedisError
from structlog.contextvars import get_contextvars

from app.core.logging import get_logger

logger = get_logger(__name__)

INGEST_JOB = "ingest_document"  # the name of the function in app/worker.py
_TIMEOUT_SECONDS = 3


def job_id_for(document_id: UUID) -> str:
    """Always the same for a document, so arq refuses to queue it a second time."""
    return f"ingest:{document_id}"


class JobQueue:
    def __init__(self, redis: ArqRedis) -> None:
        self._redis = redis

    async def ingest(self, owner_id: UUID, document_id: UUID) -> None:
        """Never raises: the document is saved, and the worker will find it anyway."""
        try:
            async with asyncio.timeout(_TIMEOUT_SECONDS):
                await self._redis.enqueue_job(
                    INGEST_JOB,
                    str(owner_id),
                    str(document_id),
                    request_id=get_contextvars().get("request_id"),
                    _job_id=job_id_for(document_id),
                )
        except (RedisError, OSError, TimeoutError) as error:
            logger.warning(
                "job_not_queued", document_id=str(document_id), error_type=type(error).__name__
            )
