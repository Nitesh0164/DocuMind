"""Uploading documents, looking them up and deleting them.

A document is a file in the storage and a row in the database. No transaction covers both,
so the file is saved first: a row without its file would be a broken document. Before the
file is saved, a row in `document_deletions` announces it. The transaction that saves the
document takes that row back. If the upload dies in between, the row stays, and a worker
removes the file. So no file is ever without one of the two rows.

Deleting works the other way round: one transaction removes the document and writes the
row in `document_deletions`. From that moment nothing in the app can reach the document.
A worker removes the file and the vectors afterwards (app/services/document_cleanup.py).
"""

import asyncio
import hashlib
from dataclasses import dataclass
from datetime import timedelta
from http import HTTPStatus
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import BinaryIO, NoReturn
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.exceptions import AppError
from app.core.logging import get_logger
from app.core.threads import run_in_thread
from app.models import ContentType, Document, DocumentStatus
from app.repositories.document import DocumentRepository, DuplicateDocumentError
from app.repositories.document_deletion import DocumentDeletionRepository
from app.schemas.document import DocumentListResponse, DocumentResponse
from app.services.cursors import decode_cursor, encode_cursor
from app.services.file_validation import HEAD_BYTES, check_format, check_video, clean_filename
from app.services.job_queue import JobQueue
from app.storage.base import Storage, StoredFileMissingError, thumbnail_key

logger = get_logger(__name__)

_COPY_BYTES = 1024 * 1024
# How long an upload has to save its file and its row. After that, a worker removes the
# file, and the upload is refused if it is still not done. Saving takes seconds.
UPLOAD_GRACE = timedelta(minutes=15)


class DocumentNotFoundError(AppError):
    """Also used for documents of other users, so nobody learns that they exist."""

    status_code = HTTPStatus.NOT_FOUND
    code = "document_not_found"


class ThumbnailNotFoundError(AppError):
    """The user's own document has no thumbnail: it is no image, or not processed yet."""

    status_code = HTTPStatus.NOT_FOUND
    code = "thumbnail_not_found"


class VideoNotFoundError(AppError):
    """The user's own document is no video, or could not be processed."""

    status_code = HTTPStatus.NOT_FOUND
    code = "video_not_found"


class DocumentLimitError(AppError):
    """The user has as many documents as one user may have."""

    status_code = HTTPStatus.CONFLICT
    code = "document_limit_reached"

    def __init__(self, limit: int) -> None:
        super().__init__(f"You have reached the limit of {limit} documents.")


class FileTooLargeError(AppError):
    status_code = HTTPStatus.REQUEST_ENTITY_TOO_LARGE
    code = "file_too_large"


class EmptyFileError(AppError):
    status_code = HTTPStatus.UNPROCESSABLE_ENTITY
    code = "empty_file"


class UploadTooSlowError(AppError):
    """Saving took longer than UPLOAD_GRACE, so the file may be removed already."""

    status_code = HTTPStatus.SERVICE_UNAVAILABLE
    code = "upload_too_slow"

    def __init__(self) -> None:
        super().__init__("The upload took too long. Please try again.")


@dataclass(frozen=True)
class _ReceivedFile:
    path: Path
    size: int
    sha256: str
    head: bytes


def _receive(source: BinaryIO, path: Path, max_bytes: int) -> _ReceivedFile:
    """Copy the upload to `path`. Counts the bytes and calculates the hash on the way."""
    size = 0
    digest = hashlib.sha256()
    head = b""
    with path.open("xb") as target:
        while block := source.read(_COPY_BYTES):
            size += len(block)
            if size > max_bytes:
                raise FileTooLargeError(f"The file is larger than {max_bytes // 1024**2} MB")
            head = head or block[:HEAD_BYTES]
            digest.update(block)
            target.write(block)
    if size == 0:
        raise EmptyFileError("The file is empty")
    return _ReceivedFile(path, size, digest.hexdigest(), head)


class DocumentService:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        storage: Storage,
        queue: JobQueue,
        settings: Settings,
    ) -> None:
        # Not one session for the whole request: an upload takes long, and it would keep a
        # database connection all the time.
        self._session_factory = session_factory
        self._storage = storage
        self._queue = queue
        self._max_bytes = settings.max_upload_bytes
        self._max_video_seconds = settings.max_video_seconds
        self._max_documents = settings.max_documents_per_user

    async def get(self, owner_id: UUID, document_id: UUID) -> Document:
        async with self._session_factory() as session:
            document = await DocumentRepository(session).get(owner_id, document_id)
        if document is None:
            raise DocumentNotFoundError("Document not found")
        return document

    async def read_thumbnail(self, owner_id: UUID, document_id: UUID) -> bytes:
        """Return a JPEG. Raises DocumentNotFoundError or ThumbnailNotFoundError."""
        document = await self.get(owner_id, document_id)
        try:
            return await self._read_file(thumbnail_key(document.storage_key))
        except StoredFileMissingError:
            raise ThumbnailNotFoundError("This document has no thumbnail") from None

    async def read_video(self, owner_id: UUID, document_id: UUID) -> bytes:
        """Return the MP4 file. Raises DocumentNotFoundError or VideoNotFoundError.

        It is kept in memory as a whole, which is fine for the 20 MB that we allow.
        """
        document = await self.get(owner_id, document_id)
        # "ready" also means that ffmpeg could read it. A broken file never reaches a browser.
        if document.type is ContentType.VIDEO and document.status is DocumentStatus.READY:
            try:
                return await self._read_file(document.storage_key)
            except StoredFileMissingError:
                logger.error("stored_file_missing", document_id=str(document.id))
        raise VideoNotFoundError("This document has no video to play")

    async def _read_file(self, key: str) -> bytes:
        with TemporaryDirectory(prefix="documind-") as folder:
            path = Path(folder, "file")
            await self._storage.load(key, path)
            return await run_in_thread(path.read_bytes)

    async def list_newest(
        self, owner_id: UUID, limit: int, cursor: str | None
    ) -> DocumentListResponse:
        """One page, the newest first. Raises InvalidCursorError."""
        after = None if cursor is None else decode_cursor(cursor)
        async with self._session_factory() as session:
            repository = DocumentRepository(session)
            # One more than needed, to know if there is another page.
            found = await repository.list_newest(owner_id, limit + 1, after=after)
            total = await repository.count(owner_id)
        page = found[:limit]
        return DocumentListResponse(
            items=[DocumentResponse.model_validate(document) for document in page],
            next_cursor=(
                encode_cursor(page[-1].created_at, page[-1].id) if len(found) > limit else None
            ),
            total=total,
        )

    async def upload(
        self, owner_id: UUID, raw_filename: str, source: BinaryIO
    ) -> tuple[Document, bool]:
        """Check and save a file, and have it processed.

        Returns the document, and False if it already existed. If that one has failed, it is
        processed again. Raises DocumentLimitError if the user has no room for a new one.
        """
        filename = clean_filename(raw_filename)
        # Removed at the end of the block, also after an error or a cancellation.
        with TemporaryDirectory(prefix="documind-") as folder:
            file = await run_in_thread(_receive, source, Path(folder, "upload"), self._max_bytes)
            content_type = check_format(file.head, filename).type
            if content_type is ContentType.VIDEO:
                await run_in_thread(check_video, file.path, self._max_video_seconds)

            existing = await self._find_by_hash(owner_id, file.sha256)
            if existing is not None:
                current = await self._restart_if_failed(existing, file.path)
                if current is not None:
                    return current, False
                # It was deleted in this very moment. Go on as with a new file.
            # A first look without a lock. It saves writing a file that would be deleted
            # again. The count that decides is in _save_row().
            await self._check_room(owner_id)

            document_id = uuid4()
            document = Document(
                id=document_id,
                owner_id=owner_id,
                filename=filename,
                type=content_type,
                size_bytes=file.size,
                file_hash=file.sha256,
                # Made by us alone. The user's file name is not part of it.
                storage_key=f"{owner_id}/{document_id}",
                status=DocumentStatus.QUEUED,
            )
            await self._announce_file(document)
            await self._save_file(document, file.path)
        saved, is_new = await self._save_row(document)
        if is_new:
            await self._queue.ingest(saved.owner_id, saved.id)
        return saved, is_new

    async def delete(self, owner_id: UUID, document_id: UUID) -> None:
        """Remove a document of this owner from the app, at once and for good.

        Its chunks and saved texts go with it, in the same transaction. The file and the
        vectors are removed by a worker afterwards. Chats keep their answers and the
        sources named there. Raises DocumentNotFoundError, also for a document of somebody
        else and for one that is deleted already.
        """
        async with self._session_factory() as session:
            repository = DocumentRepository(session)
            # Locks the row. A worker that is finishing this document, or an upload that
            # is restarting it, is done before we go on, or waits for us and finds nothing.
            found = await repository.lock(owner_id, document_id)
            if found is None:
                raise DocumentNotFoundError("Document not found")
            document = found[0]
            await DocumentDeletionRepository(session).add(
                owner_id, document.id, document.storage_key
            )
            await repository.delete(owner_id, document.id)
            await session.commit()
        logger.info(
            "document_deleted",
            document_id=str(document_id),
            user_id=str(owner_id),
            type=document.type,
            status=document.status,
        )
        # If this fails, the worker finds the row by itself within a minute.
        await self._queue.clean(document_id)

    async def _restart_if_failed(self, document: Document, path: Path) -> Document | None:
        """The document as it is now. None: it was deleted in this very moment."""
        if document.status is not DocumentStatus.FAILED:
            return document
        wrote = False
        try:
            async with self._session_factory() as session:
                repository = DocumentRepository(session)
                # Locks the row until the commit. A deletion waits for that, so it cannot
                # happen between our look at the storage and the end of the save.
                found = await repository.lock(document.owner_id, document.id)
                if found is None:
                    return None
                current = found[0]
                # Without this, a document whose file got lost could never be repaired.
                if not await self._storage.exists(document.storage_key):
                    wrote = True
                    await self._storage.save(document.storage_key, path)
                restarted = await repository.restart_failed(document.owner_id, document.id)
                await session.refresh(current)
                await session.commit()
        except BaseException:
            # If the connection broke, the row was not locked any more. Then the document
            # can be deleted by now, and nobody else would remove what we have saved.
            if wrote:
                await asyncio.shield(self._remove_if_deleted(document))
            raise
        if restarted:
            logger.info("document_restarted", document_id=str(document.id))
            await self._queue.ingest(document.owner_id, document.id)
        # As it was when we let go of the row. A deletion right after this is not our business.
        return current

    async def _remove_if_deleted(self, document: Document) -> None:
        """Never raises. What stays here is found by the clean-up, which keeps looking."""
        try:
            async with self._session_factory() as session:
                if await DocumentRepository(session).exists(document.owner_id, document.id):
                    return
            await self._storage.delete(document.storage_key)
        except Exception as error:
            logger.error("unused_file_remains", error_type=type(error).__name__)

    async def _announce_file(self, document: Document) -> None:
        """Before the file is saved: see the top of this file."""
        async with self._session_factory() as session:
            await DocumentDeletionRepository(session).announce(
                document.owner_id, document.id, document.storage_key, UPLOAD_GRACE
            )
            await session.commit()

    async def _check_room(self, owner_id: UUID) -> None:
        async with self._session_factory() as session:
            count = await DocumentRepository(session).count(owner_id)
        if count >= self._max_documents:
            self._refuse(owner_id)

    def _refuse(self, owner_id: UUID) -> NoReturn:
        logger.info("document_limit_reached", user_id=str(owner_id), limit=self._max_documents)
        raise DocumentLimitError(self._max_documents)

    async def _find_by_hash(self, owner_id: UUID, file_hash: str) -> Document | None:
        async with self._session_factory() as session:
            return await DocumentRepository(session).get_by_hash(owner_id, file_hash)

    async def _save_file(self, document: Document, path: Path) -> None:
        try:
            await self._storage.save(document.storage_key, path)
        except asyncio.CancelledError:
            # The storage may have finished just before it noticed. Or its thread is still
            # copying: then the announcement must stay, and the worker removes the rest.
            await self._remove_file(document, copy_has_ended=False)
            raise

    async def _save_row(self, document: Document) -> tuple[Document, bool]:
        try:
            async with self._session_factory() as session:
                repository = DocumentRepository(session)
                # Counting and adding are one step: see count_alone(). Every status counts,
                # also "failed". Such a document still has its row and its file.
                if await repository.count_alone(document.owner_id) >= self._max_documents:
                    self._refuse(document.owner_id)
                await repository.add(document)
                # Together with the row, or not at all: see the top of this file.
                if not await DocumentDeletionRepository(session).take_back(document.id):
                    raise UploadTooSlowError
                await session.commit()
        except (DuplicateDocumentError, DocumentLimitError):
            # Another upload at the same moment was faster. It was the same file, or it took
            # the last free place. If it was both, the user gets that document.
            await self._remove_file(document)
            existing = await self._find_by_hash(document.owner_id, document.file_hash)
            if existing is None:
                raise
            return existing, False
        except BaseException:
            # If the connection broke during the commit, the row may exist all the same.
            if not await self._may_have_been_saved(document):
                await self._remove_file(document)
            raise
        logger.info(
            "document_uploaded",
            document_id=str(document.id),
            user_id=str(document.owner_id),
            type=document.type,
            size_bytes=document.size_bytes,
        )
        return document, True

    async def _may_have_been_saved(self, document: Document) -> bool:
        """When in doubt, say yes: an unused file is better than a broken document."""
        try:
            async with self._session_factory() as session:  # rolls back at the end
                return await DocumentRepository(session).was_saved(document)
        except Exception as error:
            logger.error(
                "upload_outcome_unknown",
                storage_key=document.storage_key,
                error_type=type(error).__name__,
            )
            return True

    async def _remove_file(self, document: Document, *, copy_has_ended: bool = True) -> None:
        """Never raises, so that the original error is the one that gets reported.

        What cannot be removed here is removed by the worker: the announcement of the
        file is still there. It is only taken back if surely nothing is left.
        """
        try:
            await self._storage.delete(document.storage_key)
        except Exception as error:
            logger.error(
                "unused_file_remains",
                storage_key=document.storage_key,
                error_type=type(error).__name__,
            )
            return
        if not copy_has_ended:
            return
        try:
            async with self._session_factory() as session:
                await DocumentDeletionRepository(session).take_back(document.id)
                await session.commit()
        except Exception as error:
            # Harmless: the worker will look, and find nothing.
            logger.warning("upload_announcement_remains", error_type=type(error).__name__)
