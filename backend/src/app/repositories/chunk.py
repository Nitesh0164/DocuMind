"""Reads and writes the list of chunks. It never commits: that is the service's decision."""

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Chunk, ContentType, Document, DocumentStatus


@dataclass(frozen=True)
class ChunkPlace:
    document_id: UUID
    filename: str
    type: ContentType
    page: int | None  # PDFs only
    start_seconds: float | None  # videos only
    end_seconds: float | None


class ChunkRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def replace_all(self, document_id: UUID, chunks: Sequence[Chunk]) -> None:
        """Only call this in the transaction that has just proven the claim."""
        await self._session.execute(delete(Chunk).where(Chunk.document_id == document_id))
        self._session.add_all(chunks)
        await self._session.flush()

    async def find_ready(self, owner_id: UUID, ids: Collection[UUID]) -> dict[UUID, ChunkPlace]:
        """Find chunks in the ready documents of this owner. All other IDs are left out."""
        rows = await self._session.execute(
            select(
                Chunk.id,
                Document.id,
                Document.filename,
                Chunk.type,
                Chunk.page,
                Chunk.start_seconds,
                Chunk.end_seconds,
            )
            .join(Document, Document.id == Chunk.document_id)
            .where(
                Chunk.id.in_(ids),
                Document.owner_id == owner_id,
                Document.status == DocumentStatus.READY,
            )
        )
        return {row[0]: ChunkPlace(row[1], row[2], row[3], row[4], row[5], row[6]) for row in rows}
