"""Keeps the texts that AI models write about images and videos, so that each is paid once."""

import asyncio
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.repositories.document import DocumentRepository
from app.repositories.media_text import MediaTextRepository


@dataclass(frozen=True)
class TextKey:
    """What was asked. The same question to the same model is not asked again."""

    input_hash: str  # SHA-256 of what the model gets
    model: str
    prompt: str  # name and version


class MediaTexts:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def find(self, owner_id: UUID, document_id: UUID, key: TextKey) -> str | None:
        async with self._session_factory() as session:
            return await MediaTextRepository(session).find(
                owner_id,
                document_id,
                input_hash=key.input_hash,
                model=key.model,
                prompt=key.prompt,
            )

    async def document_is_ready(self, owner_id: UUID, document_id: UUID, index_id: UUID) -> bool:
        """Does this owner still have this document, ready and with this index in ChromaDB?

        ChromaDB keeps the text of a deleted document for a while. So whoever reads a text
        from there must ask this first, and again before the result is used.
        """
        async with self._session_factory() as session:
            return await DocumentRepository(session).is_ready_index(owner_id, document_id, index_id)

    async def save(self, document_id: UUID, key: TextKey, content: str) -> None:
        """Call this right after buying a text, before anything else can go wrong."""
        # shield: the text is paid for, so it is saved even if the worker is told to stop.
        await asyncio.shield(self._save(document_id, key, content))

    async def _save(self, document_id: UUID, key: TextKey, content: str) -> None:
        async with self._session_factory() as session:
            await MediaTextRepository(session).add(
                document_id,
                input_hash=key.input_hash,
                model=key.model,
                prompt=key.prompt,
                content=content,
            )
            await session.commit()
