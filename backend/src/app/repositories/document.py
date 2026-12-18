"""Reads and writes documents. It never commits: that is the service's decision.

Every method needs the owner's ID, so that nobody can see or change the documents of
someone else. The only exception is list_waiting(), which is for the worker.
"""

from collections.abc import Sequence
from datetime import timedelta
from uuid import UUID

from sqlalchemy import ColumnElement, and_, func, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Document, DocumentStatus


class DuplicateDocumentError(Exception):
    """This user has already uploaded the same file."""


# The time right now. now() would be the start of the transaction, which can be long ago if
# the transaction had to wait for a lock.
_NOW = func.clock_timestamp()


def _holds_claim(owner_id: UUID, document_id: UUID, claim_id: UUID) -> ColumnElement[bool]:
    return and_(
        Document.owner_id == owner_id,
        Document.id == document_id,
        Document.status == DocumentStatus.PROCESSING,
        Document.claim_id == claim_id,
    )


class DocumentRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(self, owner_id: UUID, document_id: UUID) -> Document | None:
        return await self._session.scalar(
            select(Document).where(Document.owner_id == owner_id, Document.id == document_id)
        )

    async def get_by_hash(self, owner_id: UUID, file_hash: str) -> Document | None:
        return await self._session.scalar(
            select(Document).where(Document.owner_id == owner_id, Document.file_hash == file_hash)
        )

    async def list_newest(self, owner_id: UUID, limit: int) -> Sequence[Document]:
        result = await self._session.scalars(
            select(Document)
            .where(Document.owner_id == owner_id)
            .order_by(Document.created_at.desc(), Document.id)
            .limit(limit)
        )
        return result.all()

    async def list_ready(self, owner_id: UUID, limit: int) -> tuple[Sequence[Document], int]:
        """The newest ready documents of this owner, and how many ready ones there are."""
        ready = (
            Document.owner_id == owner_id,
            Document.status == DocumentStatus.READY,
            Document.claim_id.is_not(None),  # names the valid vectors
        )
        rows = await self._session.scalars(
            select(Document)
            .where(*ready)
            .order_by(Document.created_at.desc(), Document.id)
            .limit(limit)
        )
        total = await self._session.scalar(select(func.count()).select_from(Document).where(*ready))
        return rows.all(), total or 0

    async def list_ready_indexes(self, owner_id: UUID) -> list[UUID]:
        """Return the ID of the valid index in ChromaDB for each ready document."""
        rows = await self._session.scalars(
            select(Document.claim_id).where(
                Document.owner_id == owner_id,
                Document.status == DocumentStatus.READY,
            )
        )
        return [index_id for index_id in rows if index_id is not None]

    async def add(self, document: Document) -> None:
        self._session.add(document)
        try:
            await self._session.flush()
        except IntegrityError as exc:
            if "uq_documents_owner_id_file_hash" in str(exc.orig):
                raise DuplicateDocumentError from None
            raise

    async def was_saved(self, document: Document) -> bool:
        """Find out if another transaction has saved this document. Roll back afterwards.

        A simple SELECT is not enough: if the other transaction is just finishing, its row
        is still invisible. Inserting the same row again makes PostgreSQL wait for it.
        """
        await self._session.execute(text("SET LOCAL lock_timeout = '5s'"))
        inserted = await self._session.scalar(
            insert(Document)
            .values(
                id=document.id,
                owner_id=document.owner_id,
                filename=document.filename,
                type=document.type,
                size_bytes=document.size_bytes,
                file_hash=document.file_hash,
                storage_key=document.storage_key,
            )
            .on_conflict_do_nothing()
            .returning(Document.id)
        )
        if inserted is not None:
            return False  # there was no such row
        # Something was in the way: this document, or another one with the same content.
        found = await self._session.scalar(
            select(Document.id).where(
                Document.owner_id == document.owner_id, Document.id == document.id
            )
        )
        return found is not None

    # --- For the worker ---

    async def lock(self, owner_id: UUID, document_id: UUID) -> tuple[Document, bool] | None:
        """Return the document, and if another worker is busy with it right now.

        Others who want to lock or change it wait until our transaction ends.
        """
        row = (
            await self._session.execute(
                select(Document, func.coalesce(Document.claimed_until > _NOW, False))
                .where(Document.owner_id == owner_id, Document.id == document_id)
                .with_for_update(of=Document)
            )
        ).one_or_none()
        return (row[0], row[1]) if row else None

    async def claim(
        self, owner_id: UUID, document_id: UUID, claim_id: UUID, duration: timedelta
    ) -> None:
        """Only call this after lock() has shown that the document is free."""
        await self._session.execute(
            update(Document)
            .where(Document.owner_id == owner_id, Document.id == document_id)
            .values(
                status=DocumentStatus.PROCESSING,
                attempts=Document.attempts + 1,
                claim_id=claim_id,
                claimed_until=_NOW + duration,
                error_message=None,
            )
        )

    async def is_claimed(self, owner_id: UUID, document_id: UUID, claim_id: UUID) -> bool:
        """Is this claim still the current one, and not yet expired?"""
        found = await self._session.scalar(
            select(Document.id).where(
                _holds_claim(owner_id, document_id, claim_id), Document.claimed_until > _NOW
            )
        )
        return found is not None

    async def end_claim(
        self,
        owner_id: UUID,
        document_id: UUID,
        claim_id: UUID,
        status: DocumentStatus,
        *,
        error_message: str | None = None,
        attempt_counts: bool = True,
    ) -> bool:
        """Set the new status. Returns False if the claim belongs to someone else by now."""
        changed = await self._session.scalar(
            update(Document)
            .where(_holds_claim(owner_id, document_id, claim_id))
            .values(
                status=status,
                claimed_until=None,
                error_message=error_message,
                attempts=Document.attempts if attempt_counts else Document.attempts - 1,
            )
            .returning(Document.id)
        )
        return changed is not None

    async def restart_failed(self, owner_id: UUID, document_id: UUID) -> bool:
        """Queue a failed document again, with all its attempts. False if it has not failed."""
        changed = await self._session.scalar(
            update(Document)
            .where(
                Document.owner_id == owner_id,
                Document.id == document_id,
                Document.status == DocumentStatus.FAILED,
            )
            .values(status=DocumentStatus.QUEUED, attempts=0, error_message=None)
            .returning(Document.id)
        )
        return changed is not None

    async def list_waiting(self, limit: int) -> Sequence[tuple[UUID, UUID]]:
        """Find what a worker should take, of all users: (owner ID, document ID)."""
        rows = await self._session.execute(
            select(Document.owner_id, Document.id)
            .where(
                or_(
                    Document.status == DocumentStatus.QUEUED,
                    and_(
                        Document.status == DocumentStatus.PROCESSING,
                        Document.claimed_until <= _NOW,
                    ),
                ),
            )
            .order_by(Document.updated_at)
            .limit(limit)
        )
        return [(owner_id, document_id) for owner_id, document_id in rows]
