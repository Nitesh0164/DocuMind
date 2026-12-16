"""Reads and writes documents. It never commits: that is the service's decision.

Every method that reads for a user needs the owner's ID, so that nobody can see the
documents of someone else.
"""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Document


class DuplicateDocumentError(Exception):
    """This user has already uploaded the same file."""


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
