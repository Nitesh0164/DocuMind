"""Writes the list of chunks. It never commits: that is the service's decision."""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Chunk


class ChunkRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def replace_all(self, document_id: UUID, chunks: Sequence[Chunk]) -> None:
        """Only call this in the transaction that has just proven the claim."""
        await self._session.execute(delete(Chunk).where(Chunk.document_id == document_id))
        self._session.add_all(chunks)
        await self._session.flush()
