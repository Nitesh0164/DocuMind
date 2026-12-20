"""Processes a PDF, an image or a video.

Text -> chunks -> vectors in ChromaDB -> "ready" in PostgreSQL.

A worker can crash or be stopped at any moment, and two can get the same document. So:

1. Claim the document in PostgreSQL. Everything below is done under the ID of this claim.
2. Read the file and split it into chunks. An image becomes one chunk: its description, which
   is bought and saved by image_description.py. For a video, see video_description.py.
3. Buy vectors for the texts that no earlier attempt has saved, batch by batch. Each batch
   is saved at once, so another attempt does not pay for it again.
4. Copy the vectors that already exist into our own index.
5. Compare our index in ChromaDB with the chunks, one by one.
6. In one transaction: check the claim again, save the chunk rows, set "ready".
7. Delete the indexes of earlier attempts.

Until step 6 nobody can see the result, and after it nothing can change it.

A document can be deleted while it is processed. Its row is gone then, so step 6 fails and
every check of the claim before it does. The whole attempt also runs under the lock of the
document (document_lock.py): the clean-up after a deletion waits for that lock, and so it
knows that no attempt is still writing.
"""

import asyncio
from collections.abc import Awaitable, Callable, Iterator, Sequence
from dataclasses import dataclass
from datetime import timedelta
from itertools import islice
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TypeVar
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.logging import get_logger
from app.core.threads import run_in_thread
from app.ingestion.image import convert_image
from app.ingestion.limits import PdfLimits
from app.ingestion.pdf import extract_chunks
from app.ingestion.program import UnreadableFileError
from app.llm.base import LLMError, LLMUnavailableError
from app.llm.tokenizer import load_tokenizer
from app.models import Chunk, ContentType, Document, DocumentStatus
from app.repositories.chunk import ChunkRepository
from app.repositories.document import DocumentRepository
from app.services.cost_guard import DailyLimitError, TooExpensiveError
from app.services.document_lock import DocumentLocks, HeldLock
from app.services.embeddings import EmbeddingService
from app.services.image_description import ImageDescriber
from app.services.job_queue import JobQueue
from app.services.video_description import VideoDescriber
from app.storage.base import Storage, StoredFileMissingError, thumbnail_key
from app.vectorstore.chroma import ChromaStore, ChunkText, Index

logger = get_logger(__name__)

T = TypeVar("T")

MAX_ATTEMPTS = 3
# How long to wait after the first and the second failed attempt.
RETRY_DELAYS = (timedelta(seconds=30), timedelta(minutes=2))
# The claim lasts longer than the job, so a running job normally never loses it.
JOB_DURATION = timedelta(minutes=5)
CLAIM_DURATION = timedelta(minutes=6)
BATCH_SIZE = 100  # chunks per request to OpenAI and ChromaDB
MAX_REQUEUED = 100

_LIMIT_REACHED = (
    "Your daily limit does not cover this document. Upload it again after 00:00 UTC. "
    "What is already done will not be charged again."
)
_TOO_LARGE_FOR_LIMIT = "The document is too large for your daily limit. Split it into parts."
_NOT_AVAILABLE = "The document could not be processed. Upload it again to start a new attempt."
_FILE_MISSING = "The stored file is missing. Upload it again."


class RetryLaterError(Exception):
    """The attempt failed, and the document waits for the next one."""

    def __init__(self, delay: timedelta) -> None:
        super().__init__()
        self.delay = delay


class _ClaimLostError(Exception):
    """Another worker has taken over, so this one must stop without changing anything."""


@dataclass(frozen=True)
class _Claim:
    id: UUID
    owner_id: UUID
    document_id: UUID
    attempt: int
    lock: HeldLock | None = None  # the lock of the document, which this attempt holds


def _batches(items: Sequence[T]) -> Iterator[list[T]]:
    iterator = iter(items)
    while batch := list(islice(iterator, BATCH_SIZE)):
        yield batch


class IngestionService:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        storage: Storage,
        embeddings: EmbeddingService,
        vectors: ChromaStore,
        limits: PdfLimits,
        images: ImageDescriber | None = None,
        videos: VideoDescriber | None = None,
        *,
        locks: DocumentLocks | None = None,
    ) -> None:
        """Without `images` and `videos`, only PDFs can be processed. The evals need no more.

        Without `locks`, nothing tells a clean-up that an attempt is running. Only for places
        where no document is ever deleted, like the evals. The worker always has them.
        """
        self._session_factory = session_factory
        self._storage = storage
        self._embeddings = embeddings
        self._vectors = vectors
        self._limits = limits
        self._images = images
        self._videos = videos
        self._locks = locks

    async def requeue_waiting(self, queue: JobQueue) -> None:
        """Queue all that wait or were abandoned. Those already queued stay as they are."""
        async with self._session_factory() as session:
            waiting = await DocumentRepository(session).list_waiting(MAX_REQUEUED)
        for owner_id, document_id in waiting:
            await queue.ingest(owner_id, document_id)

    async def ingest(self, owner_id: UUID, document_id: UUID) -> None:
        """Process a document if it needs it. Raises RetryLaterError if it should run again."""
        if self._locks is None:
            await self._ingest(owner_id, document_id, None)
            return
        # Taken before the row is read, and kept until the last write of this attempt.
        async with self._locks.hold(document_id) as lock:
            if lock is None:
                # Another attempt is running, or the document was deleted and is being
                # cleaned up. If it still waits afterwards, it is queued again in a minute.
                logger.info("ingestion_skipped", reason="document_busy")
                return
            await self._ingest(owner_id, document_id, lock)

    async def _ingest(self, owner_id: UUID, document_id: UUID, lock: HeldLock | None) -> None:
        claimed = await self._claim(owner_id, document_id, lock)
        if claimed is None:
            return
        document, claim = claimed
        try:
            async with asyncio.timeout(JOB_DURATION.total_seconds()):
                await self._process(document, claim)
        except asyncio.CancelledError:
            # The worker is shutting down. That is not the document's fault.
            await asyncio.shield(
                self._end(claim, DocumentStatus.QUEUED, message=None, attempt_counts=False)
            )
            raise
        except _ClaimLostError:
            logger.warning("claim_lost", claim_id=str(claim.id))
        except UnreadableFileError as error:
            await self._fail(claim, str(error))
        except StoredFileMissingError:
            logger.error("stored_file_missing")
            await self._fail(claim, _FILE_MISSING)
        except TooExpensiveError as error:
            await self._fail(
                claim, _LIMIT_REACHED if error.possible_tomorrow else _TOO_LARGE_FOR_LIMIT
            )
        except DailyLimitError:
            # It should fit, but other calls have reserved a part of the budget right now.
            await self._retry_or_fail(claim, _LIMIT_REACHED)
        except LLMError as error:
            if isinstance(error, LLMUnavailableError):
                await self._retry_or_fail(claim, _NOT_AVAILABLE)
            else:  # for example a wrong key: the next attempt would fail as well
                await self._fail(claim, _NOT_AVAILABLE)
        except Exception as error:
            logger.exception("ingestion_attempt_failed", error_type=type(error).__name__)
            await self._retry_or_fail(claim, _NOT_AVAILABLE)

    # --- The claim ---

    async def _claim(
        self, owner_id: UUID, document_id: UUID, lock: HeldLock | None
    ) -> tuple[Document, _Claim] | None:
        async with self._session_factory() as session:
            repository = DocumentRepository(session)
            row = await repository.lock(owner_id, document_id)
            if row is None:
                logger.warning("document_to_ingest_not_found")
                return None
            document, is_busy = row
            if document.status in (DocumentStatus.READY, DocumentStatus.FAILED) or is_busy:
                logger.info("ingestion_skipped", status=document.status)
                return None
            claim = _Claim(uuid4(), owner_id, document_id, document.attempts + 1, lock)
            await repository.claim(owner_id, document_id, claim.id, CLAIM_DURATION)
            if claim.attempt > MAX_ATTEMPTS:
                # The worker crashed each time, so no attempt could report its failure.
                await repository.end_claim(
                    owner_id,
                    document_id,
                    claim.id,
                    DocumentStatus.FAILED,
                    error_message=_NOT_AVAILABLE,
                    attempt_counts=False,
                )
                await session.commit()
                logger.error("ingestion_failed", reason="too many crashes")
                return None
            await session.commit()
        logger.info("ingestion_started", attempt=claim.attempt, claim_id=str(claim.id))
        return document, claim

    async def _check_claim(self, claim: _Claim) -> None:
        """Call this before anything is bought."""
        if claim.lock is not None and not await claim.lock.still_held():
            raise _ClaimLostError
        async with self._session_factory() as session:
            if not await DocumentRepository(session).is_claimed(
                claim.owner_id, claim.document_id, claim.id
            ):
                raise _ClaimLostError

    async def _check_may_write(self, claim: _Claim) -> None:
        """Call this right before every write to the storage or to ChromaDB.

        A deleted document has no row any more, and its clean-up may be over already. A
        file or a vector that is written now would stay forever. So: no row, no write. The
        claim is not asked on purpose: vectors that are paid are still saved for the next
        attempt, as long as the document exists.

        The lock must still be ours as well. If its connection broke, a clean-up could run
        next to us without either of us knowing.
        """
        if claim.lock is not None and not await claim.lock.still_held():
            raise _ClaimLostError
        async with self._session_factory() as session:
            if not await DocumentRepository(session).exists(claim.owner_id, claim.document_id):
                logger.info("ingestion_stopped", reason="document_deleted")
                raise _ClaimLostError

    async def _write(
        self,
        claim: _Claim,
        write: Callable[[], Awaitable[None]],
        undo: Callable[[], Awaitable[None]],
    ) -> None:
        """Every write to the storage or to ChromaDB goes through here.

        Before: _check_may_write(). After: the same question again. A document can be
        deleted while the write is on its way, and if we have lost our lock, its clean-up
        can even be over. Then nobody else would ever remove what we have just written, so
        we do it ourselves. This also runs after an error, a timeout or a cancellation:
        the write may have arrived all the same.
        """
        await self._check_may_write(claim)
        try:
            await write()
        except BaseException:
            await asyncio.shield(self._undo_if_deleted(claim, undo))
            raise
        if await self._undo_if_deleted(claim, undo):
            raise _ClaimLostError

    async def _undo_if_deleted(self, claim: _Claim, undo: Callable[[], Awaitable[None]]) -> bool:
        """True: the document is gone, and `undo` was tried. Never raises: what cannot be
        undone here is found by the clean-up, which keeps looking."""
        try:
            async with self._session_factory() as session:
                if await DocumentRepository(session).exists(claim.owner_id, claim.document_id):
                    return False
        except Exception as error:
            # Not known. The next question to the database, before the next step, decides.
            logger.error("ingestion_write_not_checked", error_type=type(error).__name__)
            return False
        logger.warning("ingestion_write_undone", reason="document_deleted")
        try:
            await undo()
        except Exception as error:
            logger.error("ingestion_write_not_undone", error_type=type(error).__name__)
        return True

    async def _end(
        self, claim: _Claim, status: DocumentStatus, *, message: str | None, attempt_counts: bool
    ) -> bool:
        """Give the document back. If even that fails, the claim expires by itself."""
        try:
            async with self._session_factory() as session:
                changed = await DocumentRepository(session).end_claim(
                    claim.owner_id,
                    claim.document_id,
                    claim.id,
                    status,
                    error_message=message,
                    attempt_counts=attempt_counts,
                )
                await session.commit()
        except Exception as error:
            logger.error("claim_not_ended", error_type=type(error).__name__)
            return False
        return changed

    async def _fail(self, claim: _Claim, message: str) -> None:
        if await self._end(claim, DocumentStatus.FAILED, message=message, attempt_counts=True):
            logger.warning("ingestion_failed", reason=message, attempt=claim.attempt)

    async def _retry_or_fail(self, claim: _Claim, message: str) -> None:
        if claim.attempt >= MAX_ATTEMPTS:
            await self._fail(claim, message)
        elif await self._end(claim, DocumentStatus.QUEUED, message=None, attempt_counts=True):
            raise RetryLaterError(RETRY_DELAYS[claim.attempt - 1])

    # --- The work ---

    async def _process(self, document: Document, claim: _Claim) -> None:
        with TemporaryDirectory(prefix="documind-") as folder:
            path = Path(folder, "document")
            await self._storage.load(document.storage_key, path)
            if document.type is ContentType.PDF:
                pdf_chunks = await extract_chunks(path, self._limits)
                chunks = [
                    ChunkText(i, chunk.page, chunk.text) for i, chunk in enumerate(pdf_chunks)
                ]
                tokens = [chunk.tokens for chunk in pdf_chunks]
            else:
                if document.type is ContentType.IMAGE:
                    chunks = [ChunkText(0, None, await self._describe_image(document, claim, path))]
                else:
                    chunks = await self._describe_video(claim, path)
                tokenize = await run_in_thread(load_tokenizer)
                tokens = [tokenize(chunk.text) for chunk in chunks]

        index = Index(
            id=claim.id,
            owner_id=claim.owner_id,
            document_id=claim.document_id,
            filename=document.filename,
            type=document.type.value,
            embedding_model=self._embeddings.model,
        )
        old_indexes = await self._fill_index(index, claim, chunks, tokens)
        if not await self._vectors.is_complete(index, chunks):
            raise RuntimeError("The index in ChromaDB differs from the chunks")
        await self._finish(index, claim, chunks, tokens)
        await self._remove_old_indexes(claim, old_indexes)

    async def _describe_image(self, document: Document, claim: _Claim, path: Path) -> str:
        if self._images is None:
            raise RuntimeError("There is no image describer")
        image = await convert_image(path)
        # Before anything is bought: if the storage is full, this attempt costs nothing.
        key = thumbnail_key(document.storage_key)
        if not await self._storage.exists(key):  # an earlier attempt may have saved it
            thumbnail = path.with_name("thumbnail")
            await run_in_thread(thumbnail.write_bytes, image.thumbnail)
            await self._write(
                claim,
                lambda: self._storage.save(key, thumbnail),
                lambda: self._storage.delete(key),
            )
        await self._check_claim(claim)  # a worker that was replaced must not spend money
        return await self._images.describe(claim.owner_id, claim.document_id, image)

    async def _describe_video(self, claim: _Claim, path: Path) -> list[ChunkText]:
        if self._videos is None:
            raise RuntimeError("There is no video describer")
        passages = await self._videos.describe(
            claim.owner_id, claim.document_id, path, lambda: self._check_claim(claim)
        )
        return [
            ChunkText(i, None, passage.text, passage.start, passage.end)
            for i, passage in enumerate(passages)
        ]

    async def _fill_index(
        self,
        index: Index,
        claim: _Claim,
        chunks: Sequence[ChunkText],
        tokens: Sequence[list[int]],
    ) -> frozenset[UUID]:
        """Save all chunks with their vectors. Returns the indexes of earlier attempts."""
        existing = await self._vectors.find_existing(
            claim.owner_id, claim.document_id, index.embedding_model
        )
        # The vector to use for each text. Equal texts, such as repeated pages, share one.
        sources = dict(existing.by_text_hash)
        to_buy: list[ChunkText] = []
        to_copy: list[ChunkText] = []
        for chunk in chunks:
            if chunk.text_hash in sources:
                to_copy.append(chunk)
            else:
                sources[chunk.text_hash] = index.chunk_id(chunk.position)
                to_buy.append(chunk)

        def tokens_of(chunk: ChunkText) -> list[int]:
            return tokens[chunk.position]

        if to_buy:
            await self._embeddings.check_budget(
                claim.owner_id, sum(len(tokens_of(chunk)) for chunk in to_buy)
            )
        for batch in _batches(to_buy):
            await self._check_claim(claim)  # a worker that was replaced must not spend money
            vectors = await self._embeddings.embed(
                [tokens_of(chunk) for chunk in batch], user_id=claim.owner_id
            )
            await self._save_vectors(claim, index, batch, vectors)
        # Copied last: if buying fails again and again, the copies do not pile up.
        for batch in _batches(to_copy):
            await self._check_claim(claim)
            wanted = {sources[chunk.text_hash] for chunk in batch}
            found = await self._vectors.load_vectors(claim.owner_id, claim.document_id, wanted)
            await self._save_vectors(
                claim, index, batch, [found[sources[chunk.text_hash]] for chunk in batch]
            )
        logger.info("index_filled", bought=len(to_buy), copied=len(to_copy))
        return existing.index_ids

    async def _save_vectors(
        self,
        claim: _Claim,
        index: Index,
        batch: Sequence[ChunkText],
        vectors: Sequence[Sequence[float]],
    ) -> None:
        async def save() -> None:
            await self._vectors.save(index, batch, vectors)

        async def undo() -> None:
            # Only what this attempt has written. Its index ID is its own.
            await self._vectors.delete_indexes(claim.owner_id, claim.document_id, {index.id})

        await self._write(claim, save, undo)

    async def _finish(
        self,
        index: Index,
        claim: _Claim,
        chunks: Sequence[ChunkText],
        tokens: Sequence[list[int]],
    ) -> None:
        async with self._session_factory() as session:
            # First, because it locks the row: from here on nobody can take over.
            if not await DocumentRepository(session).end_claim(
                claim.owner_id, claim.document_id, claim.id, DocumentStatus.READY
            ):
                raise _ClaimLostError
            await ChunkRepository(session).replace_all(
                claim.document_id,
                [
                    Chunk(
                        id=index.chunk_id(chunk.position),
                        document_id=claim.document_id,
                        position=chunk.position,
                        type=ContentType(index.type),
                        page=chunk.page,
                        start_seconds=chunk.start_seconds,
                        end_seconds=chunk.end_seconds,
                        token_count=len(tokens[chunk.position]),
                    )
                    for chunk in chunks
                ],
            )
            await session.commit()
        logger.info("ingestion_finished", chunks=len(chunks), attempt=claim.attempt)

    async def _remove_old_indexes(self, claim: _Claim, old_indexes: frozenset[UUID]) -> None:
        """The document is ready, so a problem here is only worth a line in the log."""
        try:
            await self._vectors.delete_indexes(
                claim.owner_id, claim.document_id, old_indexes - {claim.id}
            )
        except Exception as error:
            logger.warning("old_indexes_remain", error_type=type(error).__name__)
