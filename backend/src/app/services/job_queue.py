"""Tells the worker that a document is waiting: to be processed, or to be cleaned up after.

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

INGEST_JOB = "ingest_document"  # the names of the functions in app/worker.py
CLEAN_JOB = "clean_deleted_document"
_TIMEOUT_SECONDS = 3


def job_id_for(document_id: UUID) -> str:
    """Always the same for a document, so arq refuses to queue it a second time."""
    return f"ingest:{document_id}"


def clean_job_id_for(document_id: UUID) -> str:
    return f"cleanup:{document_id}"


class JobQueue:
    def __init__(self, redis: ArqRedis) -> None:
        self._redis = redis

    async def ingest(self, owner_id: UUID, document_id: UUID) -> None:
        """Never raises: the document is saved, and the worker will find it anyway."""
        await self._enqueue(
            INGEST_JOB, str(owner_id), str(document_id), job_id=job_id_for(document_id)
        )

    async def clean(self, document_id: UUID) -> None:
        """Have the vectors and files of a deleted document removed. Never raises: the
        row in `document_deletions` is saved, and the worker will find it anyway."""
        await self._enqueue(CLEAN_JOB, str(document_id), job_id=clean_job_id_for(document_id))

    async def _enqueue(self, job: str, *arguments: str, job_id: str) -> None:
        try:
            async with asyncio.timeout(_TIMEOUT_SECONDS):
                await self._redis.enqueue_job(
                    job,
                    *arguments,
                    request_id=get_contextvars().get("request_id"),
                    _job_id=job_id,
                )
        except (RedisError, OSError, TimeoutError) as error:
            logger.warning(
                "job_not_queued",
                job=job,
                document_id=arguments[-1],
                error_type=type(error).__name__,
            )
