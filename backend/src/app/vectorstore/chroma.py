"""The only code that talks to ChromaDB.

ChromaDB does not know our users. So every method needs the owner's ID, and adds it to the
filter or to the saved data itself.

ChromaDB also cannot check a condition while it writes, so a worker whose claim has expired
could overwrite newer data. Therefore each attempt writes under an index ID of its own, which
is the ID of its claim. PostgreSQL decides which index counts: documents.claim_id.
"""

import asyncio
import hashlib
from collections.abc import AsyncIterator, Collection, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Literal
from uuid import UUID, uuid5

import chromadb
import httpx
from chromadb.api import AsyncClientAPI
from chromadb.api.models.AsyncCollection import AsyncCollection
from chromadb.api.types import Where
from chromadb.config import Settings as ChromaSettings
from chromadb.errors import ChromaError
from pydantic import HttpUrl

from app.core.logging import get_logger

logger = get_logger(__name__)

_TIMEOUT_SECONDS = 30  # ChromaDB's own client would wait forever


class VectorStoreError(Exception):
    """ChromaDB could not be reached, or gave an answer that we did not expect."""


@dataclass(frozen=True)
class Index:
    """All vectors that one attempt writes for one document."""

    id: UUID
    owner_id: UUID
    document_id: UUID
    filename: str
    type: str
    embedding_model: str

    def chunk_id(self, position: int) -> UUID:
        """Always the same for a position, so writing twice changes nothing."""
        return uuid5(self.id, str(position))


@dataclass(frozen=True)
class ChunkText:
    position: int  # 0, 1, 2... within the document
    page: int | None  # PDFs only
    text: str = field(repr=False)
    start_seconds: float | None = None  # videos only
    end_seconds: float | None = None

    @property
    def text_hash(self) -> str:
        return hashlib.sha256(self.text.encode()).hexdigest()


@dataclass(frozen=True)
class ExistingVectors:
    """What earlier attempts have saved for a document."""

    by_text_hash: dict[str, UUID]  # vectors of the wanted model
    index_ids: frozenset[UUID]  # of any model


@dataclass(frozen=True)
class FoundChunk:
    id: UUID
    similarity: float  # 1 means the same direction, about 0 means unrelated
    text: str = field(repr=False)


COLLECTION_FAMILY = "chunks-"


def collection_name(model: str) -> str:
    """One collection per model: vectors of different models cannot be compared."""
    return f"{COLLECTION_FAMILY}{model}"


def _metadata(index: Index, chunk: ChunkText) -> dict[str, str | int | float]:
    metadata: dict[str, str | int | float] = {
        "owner_id": str(index.owner_id),
        "doc_id": str(index.document_id),
        "index_id": str(index.id),
        "filename": index.filename,
        "type": index.type,
        "position": chunk.position,
        "text_hash": chunk.text_hash,
        "embedding_model": index.embedding_model,
    }
    if chunk.page is not None:  # ChromaDB cannot store "nothing"
        metadata["page"] = chunk.page
    if chunk.start_seconds is not None and chunk.end_seconds is not None:
        metadata["start_seconds"] = chunk.start_seconds
        metadata["end_seconds"] = chunk.end_seconds
    return metadata


def _one_of(index_ids: Collection[UUID]) -> Where:
    ids: list[str | int | float | bool] = [str(index_id) for index_id in index_ids]
    listed: dict[Literal["$in", "$nin"], list[str | int | float | bool]] = {"$in": ids}
    return {"index_id": listed}


def _belongs_to(owner_id: UUID, document_id: UUID) -> list[Where]:
    return [{"owner_id": str(owner_id)}, {"doc_id": str(document_id)}]


def _whole(value: object) -> int | None:
    return value if isinstance(value, int) else None


def _seconds(value: object) -> float | None:
    return float(value) if isinstance(value, int | float) else None


class ChromaStore:
    def __init__(self, url: HttpUrl, name: str, *, family: str | None = None) -> None:
        """`name`: the collection that is read and written. `family`: how the names of all
        collections begin that can hold vectors of our documents, for example those of an
        embedding model that was used before. Only the clean-up after a deleted document
        looks into all of them. Without it, the family is the one collection."""
        self._url = url
        self._name = name
        self._family = family
        self._client: AsyncClientAPI | None = None
        self._collection: AsyncCollection | None = None
        self._lock = asyncio.Lock()

    @asynccontextmanager
    async def _connected(self) -> AsyncIterator[AsyncCollection]:
        """Limit the time, and turn all errors into one. Their messages can quote documents."""
        try:
            async with asyncio.timeout(_TIMEOUT_SECONDS):
                yield await self._get_collection()
        except (ChromaError, httpx.HTTPError, OSError, TimeoutError, ValueError) as error:
            self._collection = None  # look it up again next time, in case it is gone
            logger.warning("vector_store_failed", error_type=type(error).__name__)
            raise VectorStoreError from None

    async def _get_collection(self) -> AsyncCollection:
        """Connect on first use, so the worker can start before ChromaDB."""
        async with self._lock:
            if self._client is None:
                self._client = await chromadb.AsyncHttpClient(
                    host=self._url.host or "",
                    port=self._url.port or 8000,
                    ssl=self._url.scheme == "https",
                    settings=ChromaSettings(anonymized_telemetry=False),
                )
            if self._collection is None:
                self._collection = await self._client.get_or_create_collection(
                    self._name,
                    embedding_function=None,  # we bring our own vectors
                    configuration={"hnsw": {"space": "cosine"}},
                )
            return self._collection

    @asynccontextmanager
    async def _whole_family(self) -> AsyncIterator[list[AsyncCollection]]:
        """Like _connected(), but with every collection of the family."""
        async with self._connected() as collection:
            if self._family is None or self._client is None:
                yield [collection]
                return
            others = [
                other
                for other in await self._client.list_collections()
                if other.name.startswith(self._family) and other.name != collection.name
            ]
            yield [collection, *others]

    async def find_existing(self, owner_id: UUID, document_id: UUID, model: str) -> ExistingVectors:
        async with self._connected() as collection:
            found = await collection.get(
                where={"$and": _belongs_to(owner_id, document_id)}, include=["metadatas"]
            )
        by_text_hash: dict[str, UUID] = {}
        index_ids = set()
        for vector_id, metadata in zip(found["ids"], found["metadatas"] or [], strict=True):
            index_ids.add(UUID(str(metadata["index_id"])))
            if metadata["embedding_model"] == model:
                by_text_hash[str(metadata["text_hash"])] = UUID(vector_id)
        return ExistingVectors(by_text_hash, frozenset(index_ids))

    async def search(
        self, owner_id: UUID, index_ids: Collection[UUID], vector: Sequence[float], limit: int
    ) -> list[FoundChunk]:
        """Find the most similar chunks of this owner, but only in the given indexes."""
        if not index_ids:
            return []
        query: list[Sequence[float] | Sequence[int]] = [vector]
        async with self._connected() as collection:
            answer = await collection.query(
                query_embeddings=query,
                n_results=limit,
                where={"$and": [{"owner_id": str(owner_id)}, _one_of(index_ids)]},
                include=["documents", "distances"],
            )
        # One list per question, and we asked only one.
        ids, texts, distances = (answer["ids"], answer["documents"], answer["distances"])
        if not texts or not distances:
            raise VectorStoreError
        return [
            FoundChunk(UUID(chunk_id), 1 - distance, text)
            for chunk_id, text, distance in zip(ids[0], texts[0], distances[0], strict=True)
        ]

    async def load_vectors(
        self, owner_id: UUID, document_id: UUID, ids: Collection[UUID]
    ) -> dict[UUID, list[float]]:
        async with self._connected() as collection:
            found = await collection.get(
                ids=[str(vector_id) for vector_id in ids],
                where={"$and": _belongs_to(owner_id, document_id)},
                include=["embeddings"],
            )
        embeddings = found["embeddings"]
        vectors = {
            UUID(vector_id): [float(number) for number in embedding]
            for vector_id, embedding in zip(
                found["ids"], embeddings if embeddings is not None else [], strict=True
            )
        }
        if vectors.keys() != set(ids):
            logger.warning("vectors_missing", expected=len(ids), found=len(vectors))
            raise VectorStoreError
        return vectors

    async def load_texts(
        self, owner_id: UUID, document_id: UUID, index_id: UUID, limit: int
    ) -> tuple[list[ChunkText], int]:
        """Return the first chunks of an index in the order of the document, and how many
        chunks the index has in all.

        The caller must take `index_id` from PostgreSQL, which knows the valid index.
        """
        index: list[Where] = [*_belongs_to(owner_id, document_id), {"index_id": str(index_id)}]
        first: dict[
            Literal["$gt", "$gte", "$lt", "$lte", "$ne", "$eq", "$and", "$or"],
            str | int | float | bool,
        ] = {"$lt": limit}
        async with self._connected() as collection:
            everything = await collection.get(where={"$and": index}, include=[])
            found = await collection.get(
                where={"$and": [*index, {"position": first}]}, include=["metadatas", "documents"]
            )
        chunks = [
            ChunkText(
                position=int(str(metadata["position"])),
                page=_whole(metadata.get("page")),
                text=text,
                start_seconds=_seconds(metadata.get("start_seconds")),
                end_seconds=_seconds(metadata.get("end_seconds")),
            )
            for text, metadata in zip(
                found["documents"] or [], found["metadatas"] or [], strict=True
            )
        ]
        return sorted(chunks, key=lambda chunk: chunk.position), len(everything["ids"])

    async def save(
        self, index: Index, chunks: Sequence[ChunkText], vectors: Sequence[Sequence[float]]
    ) -> None:
        embeddings: list[Sequence[float] | Sequence[int]] = list(vectors)
        async with self._connected() as collection:
            await collection.upsert(
                ids=[str(index.chunk_id(chunk.position)) for chunk in chunks],
                embeddings=embeddings,
                documents=[chunk.text for chunk in chunks],
                metadatas=[_metadata(index, chunk) for chunk in chunks],
            )

    async def is_complete(self, index: Index, chunks: Sequence[ChunkText]) -> bool:
        """Does the index hold exactly these chunks: same IDs, texts and metadata?"""
        async with self._connected() as collection:
            found = await collection.get(
                where={
                    "$and": [
                        *_belongs_to(index.owner_id, index.document_id),
                        {"index_id": str(index.id)},
                    ]
                },
                include=["metadatas", "documents"],
            )
        actual: dict[str, tuple[str, Mapping[str, object]]] = {
            vector_id: (text, dict(metadata))
            for vector_id, text, metadata in zip(
                found["ids"], found["documents"] or [], found["metadatas"] or [], strict=True
            )
        }
        expected = {
            str(index.chunk_id(chunk.position)): (chunk.text, _metadata(index, chunk))
            for chunk in chunks
        }
        if actual != expected:
            logger.warning("index_incomplete", expected=len(expected), found=len(actual))
        return actual == expected

    async def count_document(self, owner_id: UUID, document_id: UUID) -> int:
        """How many vectors a document has, of all its attempts and in all collections of
        the family."""
        total = 0
        async with self._whole_family() as collections:
            for collection in collections:
                found = await collection.get(
                    where={"$and": _belongs_to(owner_id, document_id)}, include=[]
                )
                total += len(found["ids"])
        return total

    async def delete_document(self, owner_id: UUID, document_id: UUID) -> None:
        """Delete every vector of a document, of all its attempts and in all collections
        of the family.

        Only for a document that was deleted. It is fine if there are none. The filter is
        the ID of the document: the same file, uploaded again, is another document.
        """
        async with self._whole_family() as collections:
            for collection in collections:
                await collection.delete(where={"$and": _belongs_to(owner_id, document_id)})

    async def delete_indexes(
        self, owner_id: UUID, document_id: UUID, index_ids: Collection[UUID]
    ) -> None:
        """Delete exactly these indexes of a document, never "all except mine".

        An index that a newer attempt has created in the meantime is not in the list, so it
        is safe.
        """
        if not index_ids:
            return
        async with self._connected() as collection:
            await collection.delete(
                where={"$and": [*_belongs_to(owner_id, document_id), _one_of(index_ids)]}
            )
