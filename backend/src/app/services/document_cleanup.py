"""Removes what a deleted document has left outside PostgreSQL: its vectors and its files.

When a user deletes a document, its row is gone at once, and with it everything the app can
show or search. The vectors in ChromaDB and the files in the storage are removed here,
afterwards, by a worker. A row in `document_deletions` remembers the work until it is done,
so a crash, a restart or a lost job cannot make it forget.

One visit of a worker is called an attempt:

1. Take the row, so that no second worker starts on it. This counts the attempt.
2. Take the lock of the document. Without it, a worker is still processing that document
   and could write again, so this attempt ends here and another one follows later.
3. Make sure that the document really has no row. If it has one, touch nothing.
4. First visit ("pending"): remove the vectors, the file and the thumbnail, and check that
   all three are gone. Then the row becomes "confirming".
5. Every later visit: look again. If something is there, remove it, and start the looks
   again. If nothing is there, the row becomes "verified", and the next look comes later
   than this one: after 5 minutes, an hour, a day, and from then on once a week.

Every step can run twice without harm: "already gone" counts as done. The clean-up only
ever names the ID of the deleted document and the storage key that contains this ID. The
same file, uploaded again, is a new document with a new ID, which no old clean-up can name.

Why the row is never removed: no waiting time can prove that nothing will arrive any more.
A request that ChromaDB has received already, or a file copy in a thread that nobody can
stop, may finish after the process that started it is gone. The lock, and the questions
that the processing asks before and after each write, make this very rare. The looks that
never end make sure that it is found if it happens all the same.

After MAX_ATTEMPTS attempts without progress the row becomes "failed" and stays, with the
reason, until a person has looked at it. No failure is retried forever, and nothing is
dropped in silence.
"""

import asyncio
from datetime import timedelta
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.logging import get_logger
from app.models import DeletionStatus, DocumentDeletion
from app.repositories.document import DocumentRepository
from app.repositories.document_deletion import DocumentDeletionRepository
from app.services.document_lock import DocumentLocks
from app.services.job_queue import JobQueue
from app.storage.base import Storage, StorageError, thumbnail_key
from app.vectorstore.chroma import ChromaStore, VectorStoreError

logger = get_logger(__name__)

MAX_ATTEMPTS = 10
# An attempt ends itself after this time.
ATTEMPT_DURATION = timedelta(minutes=2)
# If a worker crashes in an attempt, others may take over after this time. It is longer
# than an attempt can last, so a running attempt is never taken over.
LEASE = timedelta(minutes=3)
# How long after removing everything the second look takes place.
CONFIRM_DELAY = timedelta(minutes=1)
# How long after each look that found nothing the next one takes place. The last value
# counts for all further looks.
RECHECK_DELAYS = (
    timedelta(minutes=5),
    timedelta(hours=1),
    timedelta(days=1),
    timedelta(days=7),
)
_FIRST_RETRY = timedelta(minutes=1)
_LONGEST_RETRY = timedelta(hours=1)
MAX_QUEUED = 100

# Why an attempt did not finish. These codes are saved and logged.
BUSY = "document_busy"  # a worker is still processing the document
NOT_EMPTY = "not_empty"  # something was still there right after removing it
FOUND_AGAIN = "found_again"  # something was there at a later look
DOCUMENT_EXISTS = "document_exists"  # the document has a row: nothing may be removed
VECTORS_UNAVAILABLE = "vectors_unavailable"
STORAGE_UNAVAILABLE = "storage_unavailable"
TOO_SLOW = "too_slow"
UNEXPECTED = "unexpected"


def retry_delay(attempt: int) -> timedelta:
    """How long to wait after the failed attempt number `attempt`: 1, 2, 4... minutes, and
    never more than an hour."""
    return min(_FIRST_RETRY * (1 << (attempt - 1)), _LONGEST_RETRY)


def recheck_delay(checks: int) -> timedelta:
    """How long to wait after the look number `checks` that found nothing."""
    return RECHECK_DELAYS[min(checks, len(RECHECK_DELAYS)) - 1]


class _NotDoneError(Exception):
    """This attempt cannot finish. `code` says why."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class DocumentCleanupService:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        storage: Storage,
        vectors: ChromaStore,
        locks: DocumentLocks,
    ) -> None:
        self._session_factory = session_factory
        self._storage = storage
        self._vectors = vectors
        self._locks = locks

    async def queue_due(self, queue: JobQueue) -> None:
        """Queue every clean-up that is due. A worker calls this once a minute, so a job
        that was lost, or that failed, is started again."""
        async with self._session_factory() as session:
            repository = DocumentDeletionRepository(session)
            given_up = await repository.give_up_exhausted(MAX_ATTEMPTS)
            await session.commit()
            due = await repository.list_due(MAX_QUEUED)
        for record in given_up:
            self._log_given_up(record, "worker_crashed")
        for document_id in due:
            await queue.clean(document_id)

    async def clean(self, document_id: UUID) -> None:
        """One attempt to clean up after this document, if one is due."""
        record = await self._take(document_id)
        if record is None:
            logger.info("document_cleanup_skipped")  # not due yet, taken, or given up
            return
        try:
            async with asyncio.timeout(ATTEMPT_DURATION.total_seconds()):
                await self._attempt(record)
        except asyncio.CancelledError:
            # The worker is shutting down. That is no failed attempt.
            await asyncio.shield(self._give_back(record))
            raise
        except _NotDoneError as problem:
            await self._postpone(record, problem.code, found_again=problem.code == FOUND_AGAIN)
        except VectorStoreError:
            await self._postpone(record, VECTORS_UNAVAILABLE)
        except StorageError:
            await self._postpone(record, STORAGE_UNAVAILABLE)
        except TimeoutError:
            await self._postpone(record, TOO_SLOW)
        except Exception as error:
            logger.exception("document_cleanup_attempt_failed", error_type=type(error).__name__)
            await self._postpone(record, UNEXPECTED)

    async def _attempt(self, record: DocumentDeletion) -> None:
        async with self._locks.hold(record.document_id) as lock:
            if lock is None:
                raise _NotDoneError(BUSY)
            # From here on, no processing of this document is running, and none that starts
            # now can write: it finds no row for the document.
            if await self._document_exists(record):
                # This must never happen: the row of a document and this row are written
                # and removed together. If it does, the document wins.
                logger.error("document_cleanup_refused", user_id=str(record.owner_id))
                raise _NotDoneError(DOCUMENT_EXISTS)
            if record.status is DeletionStatus.PENDING:
                await self._remove(record)
                if await self._leftovers(record):
                    raise _NotDoneError(NOT_EMPTY)
                await self._confirm_later(record)
                logger.info("document_cleanup_removed", user_id=str(record.owner_id))
                return
            found = await self._leftovers(record)
            if found:
                logger.warning("document_cleanup_found_again", found=found)
                await self._remove(record)
                raise _NotDoneError(FOUND_AGAIN)
            await self._found_empty(record)
        logger.info(
            "document_cleanup_verified", user_id=str(record.owner_id), checks=record.checks + 1
        )

    async def _document_exists(self, record: DocumentDeletion) -> bool:
        async with self._session_factory() as session:
            return await DocumentRepository(session).exists(record.owner_id, record.document_id)

    async def _remove(self, record: DocumentDeletion) -> None:
        await self._vectors.delete_document(record.owner_id, record.document_id)
        await self._storage.delete(record.storage_key)
        await self._storage.delete(thumbnail_key(record.storage_key))

    async def _leftovers(self, record: DocumentDeletion) -> list[str]:
        """What is still there, by name. Empty: nothing. Parts that an interrupted copy of
        a file has left count as that file."""
        found = []
        if await self._vectors.count_document(record.owner_id, record.document_id):
            found.append("vectors")
        if await self._storage.anything_left(record.storage_key):
            found.append("file")
        if await self._storage.anything_left(thumbnail_key(record.storage_key)):
            found.append("thumbnail")
        return found

    # --- The row ---

    async def _take(self, document_id: UUID) -> DocumentDeletion | None:
        async with self._session_factory() as session:
            record = await DocumentDeletionRepository(session).take(
                document_id, LEASE, MAX_ATTEMPTS
            )
            await session.commit()
        return record

    async def _confirm_later(self, record: DocumentDeletion) -> None:
        async with self._session_factory() as session:
            await DocumentDeletionRepository(session).confirm_later(
                record.document_id, CONFIRM_DELAY
            )
            await session.commit()

    async def _found_empty(self, record: DocumentDeletion) -> None:
        async with self._session_factory() as session:
            await DocumentDeletionRepository(session).found_empty(
                record.document_id, recheck_delay(record.checks + 1)
            )
            await session.commit()

    async def _postpone(
        self, record: DocumentDeletion, code: str, *, found_again: bool = False
    ) -> None:
        """Save why the attempt did not finish, and when the next one may start."""
        give_up = record.attempts >= MAX_ATTEMPTS
        delay = retry_delay(record.attempts)
        try:
            async with self._session_factory() as session:
                await DocumentDeletionRepository(session).postpone(
                    record.document_id, code, delay, give_up=give_up, found_again=found_again
                )
                await session.commit()
        except Exception as error:
            # The row is due again when its lease ends, so nothing is lost.
            logger.error("document_cleanup_not_recorded", error_type=type(error).__name__)
            return
        if give_up:
            self._log_given_up(record, code)
        else:
            logger.warning(
                "document_cleanup_postponed",
                reason=code,
                attempt=record.attempts,
                retry_in_seconds=int(delay.total_seconds()),
            )

    async def _give_back(self, record: DocumentDeletion) -> None:
        try:
            async with self._session_factory() as session:
                await DocumentDeletionRepository(session).give_back(record.document_id)
                await session.commit()
        except Exception as error:
            logger.error("document_cleanup_not_recorded", error_type=type(error).__name__)

    @staticmethod
    def _log_given_up(record: DocumentDeletion, reason: str) -> None:
        # An error, so that it stands out: from now on only a person can go on.
        logger.error(
            "document_cleanup_gave_up",
            document_id=str(record.document_id),
            user_id=str(record.owner_id),
            reason=reason,
            attempts=record.attempts,
        )
