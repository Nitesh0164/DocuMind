"""Processing documents with the real PostgreSQL and ChromaDB. OpenAI is a fake.

Most tests also replace the PDF program, to choose the chunks themselves.
"""

import asyncio
from collections.abc import Callable, Sequence
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import httpx2
import pytest
from pydantic import HttpUrl
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlalchemy.pool import AsyncAdaptedQueuePool

from app.ingestion.limits import PdfLimits
from app.ingestion.pdf import PdfChunk, UnreadablePdfError
from app.ingestion.pdf import extract_chunks as real_extract_chunks
from app.models import ContentType, Document, DocumentStatus, UsageLog
from app.repositories.chunk import ChunkRepository
from app.repositories.document import DocumentRepository
from app.services import ingestion as ingestion_module
from app.services.embeddings import EmbeddingService
from app.services.ingestion import IngestionService, RetryLaterError
from app.services.job_queue import JobQueue
from app.storage.base import StorageError
from app.storage.local import LocalStorage
from app.vectorstore.chroma import ChromaStore, ChunkText, Index, VectorStoreError
from tests.conftest import ReadLogs
from tests.files import make_pdf
from tests.integration.conftest import Sessions
from tests.integration.ingestion_world import PausedStore, World, make_chunks, numbered
from tests.llm_fakes import FakeEmbeddings, error, fake_vector
from tests.test_extract import PAGES, damage_page_text

pytestmark = pytest.mark.integration

LOST = httpx2.ReadError("connection lost")


class KilledError(BaseException):
    """Stands for a worker that disappears. No code of ours catches it."""


@pytest.fixture
def world(
    sessions: Sessions,
    tmp_path: Path,
    collection: Any,  # noqa: ANN401
    monkeypatch: pytest.MonkeyPatch,
) -> World:
    world = World(
        sessions,
        LocalStorage(tmp_path / "uploads"),
        tmp_path,
        FakeEmbeddings(),
        collection,
        pdf=numbered(5),
    )

    async def fake_extract(path: Path, limits: PdfLimits) -> list[PdfChunk]:
        if isinstance(world.pdf, Exception):
            raise world.pdf
        return world.pdf

    monkeypatch.setattr(ingestion_module, "extract_chunks", fake_extract)
    monkeypatch.setattr(ingestion_module, "BATCH_SIZE", 2)
    return world


@pytest.fixture
async def owner(world: World) -> UUID:
    return await world.add_user("a@example.com")


@pytest.fixture
async def document(world: World, owner: UUID) -> Document:
    return await world.add_document(owner)


# --- The normal case ---


async def test_real_pdf_is_saved_in_both_databases(
    world: World, owner: UUID, monkeypatch: pytest.MonkeyPatch, read_logs: ReadLogs
) -> None:
    monkeypatch.setattr(ingestion_module, "extract_chunks", real_extract_chunks)
    content = make_pdf(["Cats sleep a lot.", "", "Dogs play."])
    document = await world.add_document(owner, content)

    await world.run(document)

    rows = await world.rows(document)
    assert [row.page for row in rows] == [1, 3]
    vectors = await world.vectors(document)
    assert [vectors[str(row.id)][0] for row in rows] == ["Cats sleep a lot.", "Dogs play."]
    assert (await world.read(document)).status is DocumentStatus.READY

    async with world.sessions() as session:
        usage = (await session.scalars(select(UsageLog))).one()
    tokens = sum(row.token_count for row in rows)
    assert (usage.operation, usage.model) == ("embedding", "text-embedding-3-small")
    assert (usage.user_id, usage.input_tokens, usage.output_tokens) == (owner, tokens, 0)
    assert usage.cost_usd == tokens * Decimal("0.00000002")
    assert not usage.is_estimate
    for private in ("Cats", "report.pdf"):
        assert private not in str(read_logs())


async def test_finished_document_is_not_processed_again(world: World, document: Document) -> None:
    await world.run(document)
    before = await world.vectors(document)

    await world.run(document)

    assert len(world.openai.requests) == 3  # 5 chunks in batches of 2
    assert await world.vectors(document) == before
    await world.assert_ready(document, numbered(5))


async def test_large_document(
    world: World, document: Document, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ingestion_module, "BATCH_SIZE", 100)
    world.pdf = numbered(1050)

    await world.run(document)

    await world.assert_ready(document, numbered(1050))


async def test_repeated_text_is_paid_once(world: World, document: Document) -> None:
    chunks = make_chunks("Header", "Body", "Header", "Header")
    world.pdf = chunks

    await world.run(document)

    assert len(world.openai.bought) == 2
    await world.assert_ready(document, chunks)


async def test_documents_of_others_are_left_alone(world: World, document: Document) -> None:
    async with world.sessions() as session:
        assert await DocumentRepository(session).lock(uuid4(), document.id) is None
    await world.worker().ingest(uuid4(), document.id)
    assert (await world.read(document)).status is DocumentStatus.QUEUED
    assert world.openai.requests == []


async def test_file_that_is_no_video_is_refused_for_free(world: World, document: Document) -> None:
    async with world.sessions() as session:
        await session.execute(update(Document).values(type=ContentType.VIDEO))
        await session.commit()

    await world.run(document)

    assert (await world.read(document)).status is DocumentStatus.FAILED
    assert world.openai.requests == world.vision.requests == []
    assert world.speech.sounds == []


async def test_no_database_connection_is_held_during_the_slow_parts(
    world: World, document: Document, engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    pool = engine.pool
    assert isinstance(pool, AsyncAdaptedQueuePool)
    held: list[int] = []

    async def extract(path: Path, limits: PdfLimits) -> list[PdfChunk]:
        held.append(pool.checkedout())
        return numbered(2)

    monkeypatch.setattr(ingestion_module, "extract_chunks", extract)
    world.openai.may_answer.clear()
    task = asyncio.create_task(world.run(document))
    await world.openai.arrived.acquire()
    held.append(pool.checkedout())
    world.openai.may_answer.set()
    await task

    assert held == [0, 0]


# --- Crashes ---


STEPS: list[tuple[type, str, int, bool]] = [
    (LocalStorage, "load", 1, False),
    (ChromaStore, "find_existing", 1, True),
    (EmbeddingService, "embed", 1, False),
    (EmbeddingService, "embed", 2, True),  # paid, but not saved
    (ChromaStore, "save", 1, True),
    (ChromaStore, "save", 3, True),
    (ChromaStore, "is_complete", 1, True),
    (DocumentRepository, "end_claim", 1, True),  # within the last transaction
    (ChunkRepository, "replace_all", 1, True),
    (ChromaStore, "delete_indexes", 1, False),  # the document is already ready
]


@pytest.mark.parametrize(
    ("owner_class", "name", "call", "after"), STEPS, ids=[f"{s[1]}-{s[2]}" for s in STEPS]
)
async def test_worker_is_killed_at_any_step(
    world: World,
    document: Document,
    monkeypatch: pytest.MonkeyPatch,
    owner_class: type,
    name: str,
    call: int,
    after: bool,
) -> None:
    original = getattr(owner_class, name)
    calls = 0

    async def killed(*args: Any, **kwargs: Any) -> Any:  # noqa: ANN401
        nonlocal calls
        calls += 1
        if calls == call and not after:
            raise KilledError
        result = await original(*args, **kwargs)
        if calls == call:
            raise KilledError
        return result

    with monkeypatch.context() as only_here:
        only_here.setattr(owner_class, name, killed)
        with pytest.raises(KilledError):
            await world.run(document)
    if name != "delete_indexes":
        assert (await world.read(document)).status is DocumentStatus.PROCESSING
        assert await world.rows(document) == []
        await world.run(document)  # the claim is still valid, so nobody else may start
        assert (await world.read(document)).status is DocumentStatus.PROCESSING
        await world.expire_claim(document)

    await world.run(document)

    await world.assert_ready(document, numbered(5))
    paid_twice = 2 if (name, call) == ("embed", 2) else 0  # the batch that was not saved
    assert len(world.openai.bought) == 5 + paid_twice


async def test_document_that_kills_every_worker_fails_in_the_end(
    world: World, document: Document, monkeypatch: pytest.MonkeyPatch
) -> None:
    """arq itself would give up without telling us: "processing" forever."""

    async def crash(path: Path, limits: PdfLimits) -> list[PdfChunk]:
        raise KilledError

    monkeypatch.setattr(ingestion_module, "extract_chunks", crash)
    for _ in range(3):
        with pytest.raises(KilledError):
            await world.run(document)
        await world.expire_claim(document)
    await world.run(document)  # would raise if it tried once more

    row = await world.read(document)
    assert (row.status, row.attempts) == (DocumentStatus.FAILED, 3)
    assert row.error_message


class FakeQueue(JobQueue):
    def __init__(self) -> None:
        self.queued: list[tuple[UUID, UUID]] = []

    async def ingest(self, owner_id: UUID, document_id: UUID) -> None:
        self.queued.append((owner_id, document_id))


async def test_forgotten_and_abandoned_documents_are_found(world: World, owner: UUID) -> None:
    waiting, abandoned, busy, ready, failed, image, video = [
        await world.add_document(owner) for _ in range(7)
    ]
    async with world.sessions() as session:
        for document, status, minutes in [
            (abandoned, "processing", -1),
            (busy, "processing", 5),
            (ready, "ready", None),
            (failed, "failed", None),
        ]:
            until = None if minutes is None else func.now() + timedelta(minutes=minutes)
            await session.execute(
                update(Document)
                .where(Document.id == document.id)
                .values(status=status, claim_id=uuid4(), claimed_until=until)
            )
        for document, content_type in [(image, ContentType.IMAGE), (video, ContentType.VIDEO)]:
            await session.execute(
                update(Document).where(Document.id == document.id).values(type=content_type)
            )
        await session.commit()
    queue = FakeQueue()

    await world.worker().requeue_waiting(queue)

    assert set(queue.queued) == {(owner, d.id) for d in (waiting, abandoned, image, video)}


async def test_stopping_the_worker_gives_the_document_back(
    world: World, document: Document
) -> None:
    world.openai.may_answer.clear()
    task = asyncio.create_task(world.run(document))
    await world.openai.arrived.acquire()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    row = await world.read(document)
    assert (row.status, row.attempts) == (DocumentStatus.QUEUED, 0)
    world.openai.may_answer.set()
    await world.run(document)
    await world.assert_ready(document, numbered(5))


# --- Two workers ---


async def test_only_one_of_five_workers_takes_the_document(
    world: World, document: Document
) -> None:
    await asyncio.gather(*[world.run(document) for _ in range(5)])

    await world.assert_ready(document, numbered(5))
    assert len(world.openai.bought) == 5
    assert (await world.read(document)).attempts == 1


@pytest.mark.parametrize(
    ("method", "call"), [("find_existing", 1), ("save", 1), ("save", 2), ("is_complete", 1)]
)
@pytest.mark.parametrize("new_is_finished", [True, False])
async def test_expired_worker_cannot_change_valid_vectors(
    world: World, document: Document, method: str, call: int, new_is_finished: bool
) -> None:
    """The old worker sleeps, its claim expires, a new one takes over, the old one wakes up."""
    old_store = PausedStore(world, method, call)
    old = asyncio.create_task(world.run(document, old_store))
    await old_store.reached.wait()
    await world.expire_claim(document)

    new_store = PausedStore(world, "is_complete")
    new = asyncio.create_task(world.run(document, new_store))
    await new_store.reached.wait()  # all vectors of the new worker are saved
    claim = str((await world.read(document)).claim_id)
    if new_is_finished:
        new_store.go_on.set()
        await new

    async def valid_vectors() -> dict[str, Any]:
        found = await world.vectors(document)
        return {key: value for key, value in found.items() if value[1]["index_id"] == claim}

    before = await valid_vectors()
    assert len(before) == 5
    requests = len(world.openai.requests)

    old_store.go_on.set()
    await old  # ends quietly

    assert await valid_vectors() == before
    assert len(world.openai.requests) == requests  # and it spent nothing
    assert str((await world.read(document)).claim_id) == claim
    new_store.go_on.set()
    await new
    row = await world.read(document)
    assert (row.status, str(row.claim_id)) == (DocumentStatus.READY, claim)
    assert {str(chunk.id) for chunk in await world.rows(document)} == before.keys()


async def test_expired_worker_cannot_replace_the_rows_at_the_very_end(
    world: World, document: Document
) -> None:
    """It has already checked its index, so only the last transaction can stop it."""
    old_store = PausedStore(world, "is_complete", after=True)
    old = asyncio.create_task(world.run(document, old_store))
    await old_store.reached.wait()
    await world.expire_claim(document)
    await world.run(document)
    before = [row.id for row in await world.rows(document)]

    old_store.go_on.set()
    await old

    assert [row.id for row in await world.rows(document)] == before
    await world.assert_ready(document, numbered(5))


async def test_worker_stops_buying_when_its_claim_expires(world: World, document: Document) -> None:
    """Even if nobody has taken over yet, because that can happen at any moment."""
    store = PausedStore(world, "save")
    task = asyncio.create_task(world.run(document, store))
    await store.reached.wait()
    await world.expire_claim(document)

    store.go_on.set()
    await task

    assert len(world.openai.requests) == 1
    assert (await world.read(document)).status is DocumentStatus.PROCESSING
    await world.run(document)
    await world.assert_ready(document, numbered(5))


async def test_expired_worker_cannot_report_a_failure(world: World, document: Document) -> None:
    class FailingStore(PausedStore):
        async def save(self, *args: object) -> None:
            raise UnreadablePdfError("wrong")

    old_store = FailingStore(world, "find_existing")
    old = asyncio.create_task(world.run(document, old_store))
    await old_store.reached.wait()
    await world.expire_claim(document)
    await world.run(document)

    # Without its check of the claim, it gets as far as the failure.
    old_store.go_on.set()
    await old

    await world.assert_ready(document, numbered(5))


async def test_worker_stops_if_the_document_is_gone(world: World, document: Document) -> None:
    store = PausedStore(world, "save")
    task = asyncio.create_task(world.run(document, store))
    await store.reached.wait()
    async with world.sessions() as session:
        await session.execute(delete(Document).where(Document.id == document.id))
        await session.commit()

    store.go_on.set()
    await task

    assert len(world.openai.requests) == 1  # it bought nothing more
    assert await world.rows(document) == []


async def test_only_listed_indexes_are_deleted(world: World, document: Document) -> None:
    """A newer index that appears in the meantime is not on the list, and stays."""
    store = world.store()
    first, second, newer = [
        Index(uuid4(), document.owner_id, document.id, "a.pdf", "pdf", "model") for _ in range(3)
    ]
    for index in (first, second, newer):
        await store.save(index, [ChunkText(0, 1, "x")], [fake_vector([1])])

    await store.delete_indexes(uuid4(), document.id, [first.id])  # not the owner
    await store.delete_indexes(document.owner_id, document.id, [])
    assert len(await world.vectors(document)) == 3
    await store.delete_indexes(document.owner_id, document.id, [first.id, second.id])
    assert (await world.vectors(document)).keys() == {str(newer.chunk_id(0))}


# --- Is the index really complete? ---


async def change_one_vector(world: World, index: Index, change: str) -> None:
    first = str(index.chunk_id(0))
    metadata = dict((await world.collection.get(ids=[first]))["metadatas"][0])
    copy = {
        "embeddings": [fake_vector([9])],
        "documents": ["Chunk number 0"],
        "metadatas": [metadata],
    }
    match change:
        case "chunk missing":
            await world.collection.delete(ids=[first])
        case "one too many":
            await world.collection.upsert(ids=["extra"], **copy)
        case "wrong ID":
            await world.collection.delete(ids=[first])
            await world.collection.upsert(ids=["other"], **copy)
        case "wrong text":
            await world.collection.upsert(ids=[first], **copy | {"documents": ["Other"]})
        case field:
            value = 99 if field in ("page", "position") else str(uuid4())
            await world.collection.update(ids=[first], metadatas=[metadata | {field: value}])


@pytest.mark.parametrize(
    "change",
    [
        *("chunk missing", "one too many", "wrong ID", "wrong text"),
        *("owner_id", "doc_id", "index_id", "filename", "type", "page", "position"),
        *("text_hash", "embedding_model"),
    ],
)
async def test_document_is_not_ready_unless_every_vector_is_exact(
    world: World, document: Document, change: str
) -> None:
    answers: list[bool] = []

    class ChangedStore(ChromaStore):
        async def is_complete(self, index: Index, chunks: Sequence[ChunkText]) -> bool:
            answers.append(await super().is_complete(index, chunks))
            await change_one_vector(world, index, change)
            answers.append(await super().is_complete(index, chunks))
            return answers[-1]

    with pytest.raises(RetryLaterError):
        await world.run(document, ChangedStore(world.chroma_url, world.collection.name))

    # Checked out here, because the job would treat a failed assert as a failed attempt.
    assert answers == [True, False]
    assert (await world.read(document)).status is DocumentStatus.QUEUED
    assert await world.rows(document) == []


# --- Reusing vectors ---


async def leave_half_done(world: World, document: Document) -> None:
    """Stop an attempt after it has saved 4 of 5 chunks."""
    store = PausedStore(world, "save", call=3)
    task = asyncio.create_task(world.run(document, store))
    await store.reached.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert len(await world.vectors(document)) == 4
    world.openai.bought.clear()


async def test_saved_vectors_are_not_bought_again(world: World, document: Document) -> None:
    await leave_half_done(world, document)

    await world.run(document)

    assert world.openai.bought == [list(b"Chunk number 4")]
    await world.assert_ready(document, numbered(5))


async def test_changed_text_is_bought(world: World, document: Document) -> None:
    await leave_half_done(world, document)
    chunks = make_chunks("Chunk number 0", "New", "Chunk number 2")
    world.pdf = chunks

    await world.run(document)

    assert world.openai.bought == [list(b"New")]
    await world.assert_ready(document, chunks)


async def test_vectors_of_other_owners_and_documents_are_not_reused(
    world: World, document: Document, owner: UUID
) -> None:
    await leave_half_done(world, document)
    stranger = await world.add_user("b@example.com")

    for other_owner in (stranger, owner):
        other = await world.add_document(other_owner)
        world.openai.bought.clear()
        await world.run(other)
        assert len(world.openai.bought) == 5
        await world.assert_ready(other, numbered(5))


async def test_vectors_of_another_model_are_not_reused_but_removed(
    world: World, document: Document, monkeypatch: pytest.MonkeyPatch
) -> None:
    with monkeypatch.context() as only_here:
        only_here.setattr(EmbeddingService, "model", "an-older-model")
        await leave_half_done(world, document)

    await world.run(document)

    assert len(world.openai.bought) == 5
    await world.assert_ready(document, numbered(5))  # and no old vector is left


async def test_vectors_are_only_loaded_for_their_owner(world: World, document: Document) -> None:
    await world.run(document)
    store = world.store()
    ids = [row.id for row in await world.rows(document)]

    assert len(await store.load_vectors(document.owner_id, document.id, ids)) == 5
    for owner_id, document_id in [(uuid4(), document.id), (document.owner_id, uuid4())]:
        with pytest.raises(VectorStoreError):
            await store.load_vectors(owner_id, document_id, ids)
        found = await store.find_existing(owner_id, document_id, "text-embedding-3-small")
        assert (found.by_text_hash, found.index_ids) == ({}, frozenset())


# --- Failures ---


async def test_permanent_problem_fails_at_once_with_its_reason(
    world: World, document: Document
) -> None:
    world.pdf = UnreadablePdfError("The PDF is damaged.")

    await world.run(document)

    row = await world.read(document)
    assert (row.status, row.error_message) == (DocumentStatus.FAILED, "The PDF is damaged.")
    assert world.openai.requests == []
    assert await world.vectors(document) == {}


@pytest.mark.parametrize(
    "damage", [damage_page_text, lambda pdf: pdf[:-200]], ids=["silent", "end missing"]
)
async def test_damaged_pdf_is_never_ready(
    world: World,
    owner: UUID,
    monkeypatch: pytest.MonkeyPatch,
    damage: Callable[[bytes], bytes],
) -> None:
    monkeypatch.setattr(ingestion_module, "extract_chunks", real_extract_chunks)
    document = await world.add_document(owner, damage(make_pdf(PAGES)))

    await world.run(document)

    row = await world.read(document)
    assert row.status is DocumentStatus.FAILED
    assert "parts of it could be missing" in (row.error_message or "")
    assert world.openai.requests == []


def openai_is_down(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    world.openai.problems = [error(503)] * 9


def chroma_is_down(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    world.chroma_url = HttpUrl("http://127.0.0.1:9")


def storage_is_down(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    async def fail(*args: object) -> None:
        raise StorageError

    monkeypatch.setattr(LocalStorage, "load", fail)


def there_is_a_bug(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    world.pdf = ZeroDivisionError("private details")


@pytest.mark.parametrize(
    "problem", [openai_is_down, chroma_is_down, storage_is_down, there_is_a_bug]
)
async def test_temporary_problem_is_tried_three_times(
    world: World,
    document: Document,
    monkeypatch: pytest.MonkeyPatch,
    problem: Callable[[World, pytest.MonkeyPatch], None],
) -> None:
    problem(world, monkeypatch)
    for attempt, delay in [(1, timedelta(seconds=30)), (2, timedelta(minutes=2))]:
        with pytest.raises(RetryLaterError) as raised:
            await world.run(document)
        assert raised.value.delay == delay
        row = await world.read(document)
        assert (row.status, row.attempts) == (DocumentStatus.QUEUED, attempt)

    await world.run(document)

    row = await world.read(document)
    assert (row.status, row.attempts) == (DocumentStatus.FAILED, 3)
    assert row.error_message
    assert "private" not in row.error_message


async def test_too_slow_job_is_tried_again(
    world: World, document: Document, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ingestion_module, "JOB_DURATION", timedelta(seconds=1))
    world.openai.may_answer.clear()

    with pytest.raises(RetryLaterError):
        # Much shorter than the time limits of the OpenAI calls, which must not help here.
        async with asyncio.timeout(10):
            await world.run(document)

    assert (await world.read(document)).status is DocumentStatus.QUEUED


async def test_wrong_key_fails_at_once_and_costs_nothing(
    world: World, document: Document, owner: UUID
) -> None:
    world.openai.problems = [error(401)]

    await world.run(document)

    assert (await world.read(document)).status is DocumentStatus.FAILED
    assert len(world.openai.requests) == 1
    assert await world.spent(owner) == 0


async def test_missing_file_fails_at_once(world: World, document: Document) -> None:
    await world.storage.delete(document.storage_key)

    await world.run(document)

    row = await world.read(document)
    assert row.error_message == "The stored file is missing. Upload it again."


async def test_document_stays_ready_if_the_answer_to_the_last_commit_gets_lost(
    world: World, document: Document, monkeypatch: pytest.MonkeyPatch
) -> None:
    finish = IngestionService._finish

    async def lose_answer(*args: Any) -> None:  # noqa: ANN401
        await finish(*args)
        raise ConnectionError

    monkeypatch.setattr(IngestionService, "_finish", lose_answer)

    await world.run(document)

    await world.assert_ready(document, numbered(5))


# --- The budget ---

# 1000 tokens cost $0.00002. Each call reserves three times its cost.
THOUSAND = Decimal("0.00002")


def thousand_tokens() -> list[PdfChunk]:
    """Two chunks, which are bought in one call."""
    return [PdfChunk(page=1, text=f"Text {i}", tokens=[i] * 500) for i in (1, 2)]


async def test_document_that_can_never_fit_is_refused_for_free(
    world: World, document: Document, owner: UUID
) -> None:
    world.pdf = thousand_tokens()
    world.limit = THOUSAND / 2

    await world.run(document)

    assert "too large for your daily limit" in ((await world.read(document)).error_message or "")
    assert world.openai.requests == []
    assert await world.spent(owner) == 0


async def test_used_up_budget_fails_at_once_and_works_on_the_next_day(
    world: World, document: Document, owner: UUID
) -> None:
    chunks = thousand_tokens()
    world.pdf = chunks
    world.limit = THOUSAND * 4
    async with world.sessions() as session:
        session.add(
            UsageLog(
                user_id=owner,
                operation="chat",
                provider="openai",
                model="gpt-6-luna",
                input_tokens=1,
                output_tokens=1,
                cost_usd=THOUSAND * Decimal("3.5"),
                latency_ms=1,
            )
        )
        await session.commit()

    await world.run(document)
    assert "after 00:00 UTC" in ((await world.read(document)).error_message or "")
    assert world.openai.requests == []

    async with world.sessions() as session:
        await session.execute(update(UsageLog).values(created_at=func.now() - timedelta(days=1)))
        await DocumentRepository(session).restart_failed(owner, document.id)
        await session.commit()
    await world.run(document)
    await world.assert_ready(document, chunks)


async def test_reserved_budget_is_not_used_up_budget(
    world: World, document: Document, owner: UUID
) -> None:
    """Most of a reservation comes back within seconds, so the document waits."""
    world.pdf = thousand_tokens()
    world.limit = THOUSAND * 4
    async with world.sessions() as session:
        session.add(
            UsageLog(
                user_id=owner,
                operation="embedding",
                provider="openai",
                model="text-embedding-3-small",
                input_tokens=1,
                output_tokens=0,
                cost_usd=world.limit,
                is_estimate=True,
                latency_ms=0,
            )
        )
        await session.commit()

    with pytest.raises(RetryLaterError):
        await world.run(document)

    assert (await world.read(document)).status is DocumentStatus.QUEUED
    assert world.openai.requests == []


async def highest_total(world: World, user_id: UUID, work: asyncio.Future[Any]) -> Decimal:
    """Watch the sum of real and reserved costs while the work is running."""
    highest = Decimal(0)
    while not work.done():
        highest = max(highest, await world.spent(user_id))
        await asyncio.wait({work}, timeout=0.005)
    return max(highest, await world.spent(user_id))


@pytest.mark.parametrize(
    "problems",
    [[], [error(500), LOST, error(429), error(500)], [LOST] * 6],
    ids=["no problems", "some retries", "only lost answers"],
)
async def test_documents_compete_for_the_budget_of_one_user(
    world: World, owner: UUID, problems: list[httpx2.Response | Exception]
) -> None:
    """Ten documents at once, but the limit covers the reservations of only two."""
    documents = [await world.add_document(owner) for _ in range(10)]
    foreign = await world.add_document(await world.add_user("b@example.com"))
    world.limit = THOUSAND * 7
    world.pdf = thousand_tokens()
    world.openai.problems = list(problems)
    world.openai.may_answer.clear()

    runs = [asyncio.create_task(world.run(document)) for document in [*documents, foreign]]
    everything = asyncio.gather(*runs, return_exceptions=True)
    # OpenAI does not answer yet, so each document either waits there or was refused. Both
    # count as arrived. A document that asks after the answers could really fit into the budget.
    for run in runs:
        run.add_done_callback(lambda _: world.openai.arrived.release())
    for _ in runs:
        await world.openai.arrived.acquire()
    # Two of this user and one of the other. The others never reached OpenAI.
    assert len(world.openai.requests) == 3
    assert sum(run.done() for run in runs) == 8
    assert await world.spent(owner) == THOUSAND * 6
    world.openai.may_answer.set()
    highest = await highest_total(world, owner, everything)

    assert highest <= world.limit
    assert {type(result) for result in await everything} <= {type(None), RetryLaterError}
    states = [(await world.read(document)).status for document in documents]
    assert set(states) <= {DocumentStatus.READY, DocumentStatus.QUEUED}  # nobody gave up yet
    if not problems:
        assert states.count(DocumentStatus.READY) == 2
        assert (await world.read(foreign)).status is DocumentStatus.READY


async def test_competing_documents_stop_at_the_limit(world: World, owner: UUID) -> None:
    """Repeat until every document is ready or failed."""
    documents = [await world.add_document(owner) for _ in range(10)]
    world.limit = THOUSAND * 6
    world.pdf = thousand_tokens()

    for _ in range(4):
        work = asyncio.gather(
            *[world.run(document) for document in documents], return_exceptions=True
        )
        assert await highest_total(world, owner, work) <= world.limit

    rows = [await world.read(document) for document in documents]
    ready = [row for row in rows if row.status is DocumentStatus.READY]
    failed = [row for row in rows if row.status is DocumentStatus.FAILED]
    assert ready
    assert len(ready) + len(failed) == 10
    assert all("daily limit" in (row.error_message or "") for row in failed)
    assert await world.spent(owner) == THOUSAND * len(ready)
