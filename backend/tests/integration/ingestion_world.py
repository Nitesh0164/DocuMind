"""What the ingestion tests share: fake OpenAI and PDF program, real databases and storage."""

import asyncio
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from pydantic import HttpUrl
from sqlalchemy import func, select, text, update

from app.ingestion.limits import PdfLimits, VideoLimits
from app.ingestion.pdf import PdfChunk
from app.llm.tracing import LLMTracer
from app.models import Chunk, ContentType, Document, DocumentStatus, UsageLog, User, UserRole
from app.services.cost_guard import CostGuard
from app.services.document_lock import DocumentLocks
from app.services.embeddings import EmbeddingService
from app.services.image_description import ImageDescriber
from app.services.ingestion import IngestionService
from app.services.llm import LLMService
from app.services.media_texts import MediaTexts
from app.services.transcription import TranscriptionService
from app.services.video_description import VideoDescriber
from app.storage.local import LocalStorage
from app.vectorstore.chroma import ChromaStore
from tests.integration.conftest import Sessions
from tests.llm_fakes import FakeEmbeddings, FakeOpenAI, FakeSpeech, fake_vector

CHROMA_URL = HttpUrl("http://127.0.0.1:8001")


def make_chunks(*texts: str) -> list[PdfChunk]:
    """One page per text. Different texts get different tokens."""
    return [
        PdfChunk(page=page, text=text, tokens=list(text.encode()))
        for page, text in enumerate(texts, start=1)
    ]


def numbered(count: int) -> list[PdfChunk]:
    return make_chunks(*[f"Chunk number {number}" for number in range(count)])


@dataclass
class World:
    """Everything that ingestion needs, and ways to look at the result."""

    sessions: Sessions
    storage: LocalStorage
    folder: Path
    openai: FakeEmbeddings
    collection: Any
    pdf: list[PdfChunk] | Exception  # what the PDF program answers
    limit: Decimal = Decimal(1)
    chroma_url: HttpUrl = CHROMA_URL
    vision: FakeOpenAI = field(default_factory=FakeOpenAI)  # describes images and videos
    speech: FakeSpeech = field(default_factory=FakeSpeech)
    # True: like the real worker, which holds the lock of a document while it processes it.
    # False: like a worker that has lost that lock without noticing. Then a second worker
    # can run next to it, and only the claim protects the document.
    with_locks: bool = False

    def locks(self) -> DocumentLocks:
        return DocumentLocks(self.sessions.kw["bind"])

    def store(self) -> ChromaStore:
        return ChromaStore(self.chroma_url, self.collection.name)

    def worker(self, store: ChromaStore | None = None) -> IngestionService:
        """Each call is like another worker process."""
        guard = CostGuard(self.sessions, self.limit)
        tracer = LLMTracer(None, capture_content=False)
        texts = MediaTexts(self.sessions)
        llm = LLMService(self.vision.provider(), tracer, guard)
        speech = TranscriptionService(self.speech.transcription(), tracer, guard)
        return IngestionService(
            self.sessions,
            self.storage,
            EmbeddingService(self.openai.embeddings(), tracer, guard),
            store or self.store(),
            PdfLimits(max_pages=20),
            ImageDescriber(texts, llm),
            VideoDescriber(texts, llm, speech, guard, VideoLimits(max_seconds=180)),
            locks=self.locks() if self.with_locks else None,
        )

    async def run(self, document: Document, store: ChromaStore | None = None) -> None:
        await self.worker(store).ingest(document.owner_id, document.id)

    async def add_user(self, email: str) -> UUID:
        async with self.sessions() as session:
            user = User(email=email, password_hash="x", role=UserRole.USER)  # noqa: S106
            session.add(user)
            await session.commit()
        return user.id

    async def add_document(
        self, owner_id: UUID, content: bytes = b"%PDF-", type: ContentType = ContentType.PDF
    ) -> Document:
        document_id = uuid4()
        document = Document(
            id=document_id,
            owner_id=owner_id,
            filename={"pdf": "report.pdf", "image": "photo.png", "video": "film.mp4"}[type],
            type=type,
            size_bytes=len(content),
            file_hash=uuid4().hex * 2,
            storage_key=f"{owner_id}/{document_id}",
            status=DocumentStatus.QUEUED,
        )
        source = self.folder / uuid4().hex
        await asyncio.to_thread(source.write_bytes, content)
        await self.storage.save(document.storage_key, source)
        async with self.sessions() as session:
            session.add(document)
            await session.commit()
        return document

    async def read(self, document: Document) -> Document:
        async with self.sessions() as session:
            return (await session.scalars(select(Document).where(Document.id == document.id))).one()

    async def rows(self, document: Document) -> list[Chunk]:
        async with self.sessions() as session:
            query = select(Chunk).where(Chunk.document_id == document.id).order_by(Chunk.position)
            return list(await session.scalars(query))

    async def vectors(self, document: Document) -> dict[str, Any]:
        """Everything that ChromaDB has for a document, by ID."""
        found = await self.collection.get(
            where={"doc_id": str(document.id)}, include=["metadatas", "documents", "embeddings"]
        )
        columns = (found[name] for name in ("ids", "documents", "metadatas", "embeddings"))
        return {
            vector_id: (chunk_text, metadata, [round(float(n), 4) for n in embedding])
            for vector_id, chunk_text, metadata, embedding in zip(*columns, strict=True)
        }

    async def spent(self, user_id: UUID) -> Decimal:
        """Real and reserved costs together."""
        async with self.sessions() as session:
            total = await session.scalar(
                select(func.sum(UsageLog.cost_usd)).where(UsageLog.user_id == user_id)
            )
        return total or Decimal(0)

    async def expire_claim(self, document: Document) -> None:
        async with self.sessions() as session:
            await session.execute(
                update(Document)
                .where(Document.id == document.id)
                .values(claimed_until=text("now() - interval '1 second'"))
            )
            await session.commit()

    async def assert_ready(self, document: Document, chunks: Sequence[PdfChunk]) -> None:
        """Exactly these chunks, in both databases, under the same IDs."""
        row = await self.read(document)
        assert (row.status, row.error_message) == (DocumentStatus.READY, None)
        assert row.claimed_until is None
        rows = await self.rows(document)
        assert [(c.position, c.page, c.token_count) for c in rows] == [
            (position, chunk.page, len(chunk.tokens)) for position, chunk in enumerate(chunks)
        ]
        vectors = await self.vectors(document)
        assert vectors.keys() == {str(c.id) for c in rows}
        for saved, chunk in zip(rows, chunks, strict=True):
            chunk_text, metadata, vector = vectors[str(saved.id)]
            assert chunk_text == chunk.text
            assert vector == fake_vector(chunk.tokens)
            assert metadata["owner_id"] == str(document.owner_id)
            assert metadata["doc_id"] == str(document.id)
            assert metadata["index_id"] == str(row.claim_id)
            assert (metadata["filename"], metadata["type"]) == (document.filename, "pdf")
            assert (metadata["page"], metadata["position"]) == (chunk.page, saved.position)


class PausedStore(ChromaStore):
    """Stops before (or after) one call of a method until the test lets it go on."""

    def __init__(self, world: World, method: str, call: int = 1, *, after: bool = False) -> None:
        super().__init__(world.chroma_url, world.collection.name)
        self.reached, self.go_on = asyncio.Event(), asyncio.Event()
        original: Callable[..., Any] = getattr(self, method)
        calls = 0

        async def paused(*args: Any, **kwargs: Any) -> Any:  # noqa: ANN401
            nonlocal calls
            calls += 1
            if calls != call:
                return await original(*args, **kwargs)
            result = await original(*args, **kwargs) if after else None
            self.reached.set()
            await self.go_on.wait()
            return result if after else await original(*args, **kwargs)

        setattr(self, method, paused)
