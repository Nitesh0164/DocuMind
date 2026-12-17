"""Reads and writes texts about images. It never commits: that is the service's decision."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Document, MediaText


class MediaTextRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def find(
        self, owner_id: UUID, document_id: UUID, *, input_hash: str, model: str, prompt: str
    ) -> str | None:
        return await self._session.scalar(
            select(MediaText.content)
            .join(Document, Document.id == MediaText.document_id)
            .where(
                Document.owner_id == owner_id,
                MediaText.document_id == document_id,
                MediaText.input_hash == input_hash,
                MediaText.model == model,
                MediaText.prompt == prompt,
            )
        )

    async def add(
        self, document_id: UUID, *, input_hash: str, model: str, prompt: str, content: str
    ) -> None:
        """The caller has claimed this document for its owner. Keeps a text that exists already."""
        await self._session.execute(
            insert(MediaText)
            .values(
                document_id=document_id,
                input_hash=input_hash,
                model=model,
                prompt=prompt,
                content=content,
            )
            .on_conflict_do_nothing()
        )
