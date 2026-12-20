"""Cleaning up after deleted documents, with the real PostgreSQL, ChromaDB and storage.

The route that deletes a document comes in the next step. Here, delete_row() does what it
will do: in one transaction, it remembers the clean-up and deletes the row.
"""

import asyncio
from datetime import timedelta
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import chromadb
import pytest
from sqlalchemy import delete, select, text, update
from sqlalchemy.exc import IntegrityError

from app.ingestion.image import convert_image
from app.ingestion.limits import PdfLimits
from app.ingestion.pdf import PdfChunk
from app.models import ContentType, DeletionStatus, Document, DocumentDeletion, DocumentStatus
from app.repositories.document_deletion import DocumentDeletionRepository
from app.services import document_cleanup as cleanup_module
from app.services import ingestion as ingestion_module
from app.services.document_cleanup import (
    CONFIRM_DELAY,
    LEASE,
    MAX_ATTEMPTS,
    DocumentCleanupService,
    recheck_delay,
    retry_delay,
)
from app.services.document_lock import lock_key
from app.services.job_queue import JobQueue
from app.storage.base import Storage, StorageError, thumbnail_key
from app.storage.local import LocalStorage
from app.vectorstore.chroma import ChromaStore, VectorStoreError
from tests.conftest import ReadLogs
from tests.files import make_image
from tests.integration.conftest import Sessions
from tests.integration.ingestion_world import PausedStore, World, numbered
from tests.integration.test_document_lock import KILL_HOLDER
from tests.llm_fakes import FakeEmbeddings

pytestmark = pytest.mark.integration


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
        with_locks=True,  # like the real worker
    )

    async def fake_extract(path: Path, limits: PdfLimits) -> list[PdfChunk]:
        assert not isinstance(world.pdf, Exception)
        return world.pdf

    monkeypatch.setattr(ingestion_module, "extract_chunks", fake_extract)
    monkeypatch.setattr(ingestion_module, "BATCH_SIZE", 2)
    return world


@pytest.fixture
async def owner(world: World) -> UUID:
    return await world.add_user("a@example.com")


@pytest.fixture
async def document(world: World, owner: UUID) -> Document:
    """Processed, with five vectors, a file and a thumbnail."""
    document = await world.add_document(owner)
    await world.run(document)
    await add_thumbnail(world, document)
    return document


async def add_thumbnail(world: World, document: Document) -> None:
    source = world.folder / uuid4().hex
    await asyncio.to_thread(source.write_bytes, b"small picture")
    await world.storage.save(thumbnail_key(document.storage_key), source)


async def delete_row(world: World, document: Document) -> None:
    async with world.sessions() as session:
        await DocumentDeletionRepository(session).add(
            document.owner_id, document.id, document.storage_key
        )
        await session.execute(delete(Document).where(Document.id == document.id))
        await session.commit()


def cleaner(
    world: World, store: ChromaStore | None = None, storage: Storage | None = None
) -> DocumentCleanupService:
    """Each call is like another worker process."""
    return DocumentCleanupService(
        world.sessions, storage or world.storage, store or world.store(), world.locks()
    )


async def record_of(world: World, document: Document) -> DocumentDeletion | None:
    async with world.sessions() as session:
        return await DocumentDeletionRepository(session).get(document.id)


async def state_of(world: World, document: Document) -> tuple[str, int, str | None]:
    record = await record_of(world, document)
    assert record is not None
    return record.status.value, record.attempts, record.last_error


async def seconds_until_due(world: World, document: Document) -> float:
    query = text(
        "SELECT extract(epoch FROM next_attempt_at - clock_timestamp())"
        " FROM document_deletions WHERE document_id = :id"
    )
    async with world.sessions() as session:
        return float(await session.scalar(query, {"id": document.id}))


async def make_due(world: World, document: Document) -> None:
    """Like waiting until the next attempt may start."""
    async with world.sessions() as session:
        await session.execute(
            update(DocumentDeletion)
            .where(DocumentDeletion.document_id == document.id)
            .values(next_attempt_at=text("now() - interval '1 second'"))
        )
        await session.commit()


async def what_is_left(world: World, document: Document) -> dict[str, object]:
    return {
        "vectors": len(await world.vectors(document)),
        "file": await world.storage.exists(document.storage_key),
        "thumbnail": await world.storage.exists(thumbnail_key(document.storage_key)),
    }


async def end_connection_of_the_lock(world: World, document: Document) -> None:
    """Like a network problem between the worker and PostgreSQL. Nobody releases the lock."""
    first, second = lock_key(document.id)
    async with world.sessions() as session:
        await session.execute(KILL_HOLDER, {"first": first, "second": second})


async def lock_is_free(world: World, document: Document) -> bool:
    async with world.locks().hold(document.id) as lock:
        return lock is not None


EVERYTHING = {"vectors": 5, "file": True, "thumbnail": True}
NOTHING = {"vectors": 0, "file": False, "thumbnail": False}
VERIFIED = ("verified", 0, None)


class FailingStore(ChromaStore):
    def __init__(self, world: World, problem: BaseException) -> None:
        super().__init__(world.chroma_url, world.collection.name)
        self._problem = problem

    async def delete_document(self, owner_id: UUID, document_id: UUID) -> None:
        raise self._problem


class FailingStorage(LocalStorage):
    async def delete(self, key: str) -> None:
        raise StorageError


class FakeQueue(JobQueue):
    def __init__(self) -> None:
        self.cleaned: list[UUID] = []

    async def clean(self, document_id: UUID) -> None:
        self.cleaned.append(document_id)


# --- The normal case ---


async def test_first_visit_removes_everything_and_the_second_one_confirms_it(
    world: World, document: Document, read_logs: ReadLogs
) -> None:
    assert await what_is_left(world, document) == EVERYTHING
    await delete_row(world, document)

    await cleaner(world).clean(document.id)

    assert await what_is_left(world, document) == NOTHING
    # The row stays for a second look, about a minute later, with all attempts back.
    assert await state_of(world, document) == ("confirming", 0, None)
    wait = await seconds_until_due(world, document)
    assert CONFIRM_DELAY.total_seconds() - 10 < wait <= CONFIRM_DELAY.total_seconds()

    await cleaner(world).clean(document.id)  # too early: nothing happens
    assert await state_of(world, document) == ("confirming", 0, None)

    await make_due(world, document)
    await cleaner(world).clean(document.id)

    # The row stays, to be looked at again from time to time.
    assert await state_of(world, document) == VERIFIED
    assert await lock_is_free(world, document)
    events = [line["event"] for line in read_logs() if line["event"].startswith("document_")]
    assert events == [
        "document_cleanup_removed",
        "document_cleanup_skipped",
        "document_cleanup_verified",
    ]


async def test_document_that_was_never_processed_is_cleaned_up(world: World, owner: UUID) -> None:
    """It has a file, but no vectors and no thumbnail. "Already gone" counts as done."""
    document = await world.add_document(owner)
    await delete_row(world, document)

    await cleaner(world).clean(document.id)
    await make_due(world, document)
    await cleaner(world).clean(document.id)

    assert await what_is_left(world, document) == NOTHING
    assert await state_of(world, document) == VERIFIED


async def test_cleaning_what_is_already_gone_changes_nothing(
    world: World, document: Document
) -> None:
    await delete_row(world, document)
    await world.collection.delete(where={"doc_id": str(document.id)})
    await world.storage.delete(document.storage_key)
    await world.storage.delete(thumbnail_key(document.storage_key))

    await cleaner(world).clean(document.id)

    assert await state_of(world, document) == ("confirming", 0, None)


async def test_something_that_arrives_late_is_removed_at_the_second_look(
    world: World, document: Document, read_logs: ReadLogs
) -> None:
    """A write that was on its way when the processing ended can land after the first visit."""
    late = await world.vectors(document)
    await delete_row(world, document)
    await cleaner(world).clean(document.id)

    ids = list(late)
    await world.collection.add(
        ids=ids,
        documents=[late[key][0] for key in ids],
        metadatas=[late[key][1] for key in ids],
        embeddings=[late[key][2] for key in ids],
    )
    await add_thumbnail(world, document)
    await make_due(world, document)
    await cleaner(world).clean(document.id)

    assert await what_is_left(world, document) == NOTHING
    # It has to see "nothing" again, at a later look.
    assert await state_of(world, document) == ("confirming", 1, "found_again")
    [warning] = [line for line in read_logs() if line["event"] == "document_cleanup_found_again"]
    assert warning["found"] == ["vectors", "thumbnail"]

    await make_due(world, document)
    await cleaner(world).clean(document.id)

    assert await state_of(world, document) == VERIFIED


async def test_cleaned_document_is_looked_at_again_and_again(
    world: World, document: Document
) -> None:
    """No waiting time proves that nothing arrives any more. So the looks never end: they
    only get rarer."""
    await delete_row(world, document)
    await cleaner(world).clean(document.id)
    waits = []

    for look in range(1, 7):
        await make_due(world, document)
        await cleaner(world).clean(document.id)
        record = await record_of(world, document)
        assert record is not None
        assert (record.status, record.checks) == (DeletionStatus.VERIFIED, look)
        waits.append(round(await seconds_until_due(world, document) / 60))

    assert waits == [5, 60, 24 * 60, 7 * 24 * 60, 7 * 24 * 60, 7 * 24 * 60]
    assert [recheck_delay(look).total_seconds() / 60 for look in range(1, 7)] == waits


async def test_something_that_arrives_after_a_good_look_is_still_found(
    world: World, document: Document, read_logs: ReadLogs
) -> None:
    """Like a request that ChromaDB had received before its sender died, and that it only
    worked on much later."""
    late = await world.vectors(document)
    await delete_row(world, document)
    for _ in range(3):  # removed, and two looks that found nothing
        await cleaner(world).clean(document.id)
        await make_due(world, document)
    assert (await record_of(world, document)).checks == 2  # type: ignore[union-attr]

    ids = list(late)
    await world.collection.add(
        ids=ids,
        documents=[late[key][0] for key in ids],
        metadatas=[late[key][1] for key in ids],
        embeddings=[late[key][2] for key in ids],
    )
    await cleaner(world).clean(document.id)

    assert await what_is_left(world, document) == NOTHING
    record = await record_of(world, document)
    assert record is not None
    # The looks start again from the beginning.
    assert (record.status, record.checks, record.last_error) == (
        DeletionStatus.CONFIRMING,
        0,
        "found_again",
    )
    assert "document_cleanup_found_again" in [line["event"] for line in read_logs()]

    await make_due(world, document)
    await cleaner(world).clean(document.id)
    assert await state_of(world, document) == VERIFIED


async def test_parts_of_an_interrupted_copy_are_removed_too(
    world: World, document: Document, tmp_path: Path
) -> None:
    """A worker that dies while it copies a file leaves a part with a random name."""
    folder = tmp_path / "uploads" / str(document.owner_id)
    parts = [
        folder / f"{document.id}.{uuid4().hex}.part",
        folder / f"{document.id}-thumbnail.{uuid4().hex}.part",
    ]
    stranger = folder / f"{uuid4()}.{uuid4().hex}.part"  # of another document of this user
    for part in [*parts, stranger]:
        part.write_bytes(b"half a file")
    await delete_row(world, document)

    await cleaner(world).clean(document.id)

    assert not any(part.exists() for part in parts)
    assert stranger.exists()
    assert await state_of(world, document) == ("confirming", 0, None)

    # A part that appears later counts as "something is there", like the file itself.
    parts[0].write_bytes(b"half a file")
    await make_due(world, document)
    await cleaner(world).clean(document.id)

    assert not parts[0].exists()
    assert await state_of(world, document) == ("confirming", 1, "found_again")


async def test_vectors_of_an_earlier_embedding_model_are_removed_too(
    world: World, document: Document
) -> None:
    """Each embedding model has a collection of its own. The clean-up looks into all whose
    name begins like ours, and into no other."""
    client = await chromadb.AsyncHttpClient(host="127.0.0.1", port=8001)
    vectors = await world.vectors(document)
    names = [f"{world.collection.name}-old-model", f"other-{uuid4()}"]
    try:
        for name in names:
            other = await client.get_or_create_collection(name, embedding_function=None)
            await other.add(
                ids=list(vectors),
                documents=[passage for passage, _, _ in vectors.values()],
                metadatas=[metadata for _, metadata, _ in vectors.values()],
                embeddings=[embedding for _, _, embedding in vectors.values()],
            )
        await delete_row(world, document)
        family = ChromaStore(world.chroma_url, world.collection.name, family=world.collection.name)

        assert await family.count_document(document.owner_id, document.id) == 10
        await cleaner(world, family).clean(document.id)

        assert await state_of(world, document) == ("confirming", 0, None)
        in_family, outside = [await client.get_collection(name) for name in names]
        assert await world.vectors(document) == {}
        assert (await in_family.get(include=[]))["ids"] == []
        assert len((await outside.get(include=[]))["ids"]) == 5
    finally:
        for name in names:
            await client.delete_collection(name)


async def test_cleanup_never_touches_a_document_that_has_a_row(
    world: World, document: Document, read_logs: ReadLogs
) -> None:
    """The two rows are written and removed together, so this cannot happen. If it does
    all the same, for example by a mistake in a later change, the document wins."""
    async with world.sessions() as session:
        await DocumentDeletionRepository(session).add(
            document.owner_id, document.id, document.storage_key
        )
        await session.commit()

    await cleaner(world).clean(document.id)

    assert await what_is_left(world, document) == EVERYTHING
    await world.assert_ready(document, numbered(5))
    assert await state_of(world, document) == ("pending", 1, "document_exists")
    [line] = [line for line in read_logs() if line["event"] == "document_cleanup_refused"]
    assert line["level"] == "error"


# --- The same file again, and other users ---


async def test_old_cleanup_cannot_touch_the_same_file_that_was_uploaded_again(
    world: World, owner: UUID, document: Document
) -> None:
    """The new upload is another document: another ID, another storage key."""
    await delete_row(world, document)
    again = await world.add_document(owner)  # the same bytes
    async with world.sessions() as session:
        await session.execute(
            update(Document).where(Document.id == again.id).values(file_hash=document.file_hash)
        )
        await session.commit()
    await world.run(again)
    await add_thumbnail(world, again)

    await cleaner(world).clean(document.id)
    await make_due(world, document)
    await cleaner(world).clean(document.id)

    assert await what_is_left(world, document) == NOTHING
    assert await state_of(world, document) == VERIFIED
    assert await what_is_left(world, again) == EVERYTHING
    await world.assert_ready(again, numbered(5))


async def test_same_file_of_another_user_is_left_alone(world: World, document: Document) -> None:
    other_owner = await world.add_user("b@example.com")
    theirs = await world.add_document(other_owner)
    await world.run(theirs)
    await add_thumbnail(world, theirs)
    await delete_row(world, document)

    await cleaner(world).clean(document.id)
    await make_due(world, document)
    await cleaner(world).clean(document.id)

    assert await what_is_left(world, document) == NOTHING
    assert await what_is_left(world, theirs) == EVERYTHING
    await world.assert_ready(theirs, numbered(5))


async def test_only_vectors_of_the_owner_are_removed(world: World, document: Document) -> None:
    """Two users never share a document ID. The clean-up filters by the owner all the same,
    like every other question to ChromaDB."""
    stranger = str(uuid4())
    vectors = await world.vectors(document)
    await world.collection.add(
        ids=[f"stranger-{vector_id}" for vector_id in vectors],
        documents=[passage for passage, _, _ in vectors.values()],
        metadatas=[metadata | {"owner_id": stranger} for _, metadata, _ in vectors.values()],
        embeddings=[embedding for _, _, embedding in vectors.values()],
    )
    await delete_row(world, document)

    await cleaner(world).clean(document.id)

    assert await state_of(world, document) == ("confirming", 0, None)
    kept = await world.collection.get(where={"doc_id": str(document.id)}, include=["metadatas"])
    assert [metadata["owner_id"] for metadata in kept["metadatas"]] == [stranger] * 5


async def test_cleanup_cannot_name_the_file_of_another_document(
    world: World, document: Document
) -> None:
    """The database itself refuses a storage key that does not hold the ID of the document."""
    other = await world.add_document(document.owner_id)

    with pytest.raises(IntegrityError, match="ck_document_deletions_storage_key_of_document"):
        async with world.sessions() as session:
            await DocumentDeletionRepository(session).add(
                document.owner_id, document.id, other.storage_key
            )


async def test_document_has_only_one_cleanup(world: World, document: Document) -> None:
    await delete_row(world, document)

    with pytest.raises(IntegrityError, match="uq_document_deletions_document_id"):
        async with world.sessions() as session:
            await DocumentDeletionRepository(session).add(
                document.owner_id, document.id, document.storage_key
            )


# --- While the document is still being processed ---


async def test_processing_under_the_lock_works_and_frees_it(world: World, owner: UUID) -> None:
    document = await world.add_document(owner)

    await world.run(document)

    await world.assert_ready(document, numbered(5))
    assert await lock_is_free(world, document)


async def test_cleanup_waits_until_the_processing_has_ended(
    world: World, owner: UUID, read_logs: ReadLogs
) -> None:
    """Not a guess from a clock: as long as the worker holds the lock, nothing is final."""
    document = await world.add_document(owner)
    store = PausedStore(world, "save", call=2)
    processing = asyncio.create_task(world.run(document, store))
    await store.reached.wait()  # two vectors are saved, and two more are on their way
    await delete_row(world, document)

    for attempt in (1, 2, 3):
        await cleaner(world).clean(document.id)
        assert await state_of(world, document) == ("pending", attempt, "document_busy")
        await make_due(world, document)
    assert (await what_is_left(world, document))["vectors"] == 2  # nothing was touched

    store.go_on.set()
    await processing  # ends quietly: its document is gone

    assert len(world.openai.requests) == 2  # it bought nothing more
    await cleaner(world).clean(document.id)
    assert await what_is_left(world, document) == NOTHING
    await make_due(world, document)
    await cleaner(world).clean(document.id)
    assert await state_of(world, document) == VERIFIED
    assert await what_is_left(world, document) == NOTHING
    assert "claim_lost" in [line["event"] for line in read_logs()]


async def test_processing_that_starts_after_the_deletion_writes_nothing(
    world: World, owner: UUID
) -> None:
    """Its job was still in the queue. It finds no row, so it does not even begin."""
    document = await world.add_document(owner, make_image(), ContentType.IMAGE)
    await delete_row(world, document)
    await cleaner(world).clean(document.id)
    await make_due(world, document)
    await cleaner(world).clean(document.id)

    await world.run(document)

    assert await what_is_left(world, document) == NOTHING
    assert world.openai.requests == []
    assert world.vision.requests == []


async def test_processing_does_not_start_during_a_cleanup(
    world: World, owner: UUID, read_logs: ReadLogs
) -> None:
    document = await world.add_document(owner)

    async with world.locks().hold(document.id) as lock:  # as the clean-up does
        assert lock is not None
        await world.run(document)

    assert (await world.read(document)).status is DocumentStatus.QUEUED  # for a later try
    assert world.openai.requests == []
    [line] = [line for line in read_logs() if line["event"] == "ingestion_skipped"]
    assert line["reason"] == "document_busy"


async def test_paid_vectors_are_not_saved_for_a_document_that_is_gone(
    world: World, owner: UUID
) -> None:
    """The row is asked for right before the write, not only before the purchase."""
    document = await world.add_document(owner)
    world.openai.may_answer.clear()
    processing = asyncio.create_task(world.run(document))
    await world.openai.arrived.acquire()  # the first request is at OpenAI
    await delete_row(world, document)

    world.openai.may_answer.set()
    await processing

    assert len(world.openai.requests) == 1
    assert await world.vectors(document) == {}


async def test_thumbnail_is_not_saved_for_a_document_that_is_gone(
    world: World, owner: UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    document = await world.add_document(owner, make_image(), ContentType.IMAGE)

    async def convert_and_delete(path: Path) -> Any:  # noqa: ANN401
        image = await convert_image(path)
        await delete_row(world, document)  # while the worker was busy with the picture
        return image

    monkeypatch.setattr(ingestion_module, "convert_image", convert_and_delete)

    await world.run(document)

    assert not await world.storage.exists(thumbnail_key(document.storage_key))
    assert world.vision.requests == []  # and no description was bought


async def test_worker_that_has_lost_its_lock_stops_writing(
    world: World, owner: UUID, read_logs: ReadLogs
) -> None:
    """Its connection broke, so a clean-up could run next to it. It must find out itself."""
    document = await world.add_document(owner)
    store = PausedStore(world, "save", call=1)
    processing = asyncio.create_task(world.run(document, store))
    await store.reached.wait()
    await end_connection_of_the_lock(world, document)

    store.go_on.set()
    await processing

    # The write that was on its way arrived. No later one was made.
    assert len(await world.vectors(document)) == 2
    assert len(world.openai.requests) == 1  # and nothing more was bought
    assert (await world.read(document)).status is DocumentStatus.PROCESSING  # until the claim ends
    assert "document_lock_lost" in [line["event"] for line in read_logs()]
    assert await lock_is_free(world, document)


async def test_worker_that_loses_its_lock_while_it_buys_does_not_write(
    world: World, owner: UUID
) -> None:
    """The lock was fine before the purchase. It is asked again right before the write."""
    document = await world.add_document(owner)
    world.openai.may_answer.clear()
    processing = asyncio.create_task(world.run(document))
    await world.openai.arrived.acquire()  # the first request is at OpenAI
    await end_connection_of_the_lock(world, document)

    world.openai.may_answer.set()
    await processing

    assert await world.vectors(document) == {}
    assert len(world.openai.requests) == 1


class SlowStore(ChromaStore):
    """Its writes arrive, but the answer comes late, or as an error."""

    def __init__(self, world: World, when_saved: Any, problem: BaseException | None) -> None:  # noqa: ANN401
        super().__init__(world.chroma_url, world.collection.name)
        self._when_saved = when_saved
        self._problem = problem

    async def save(self, *args: Any, **kwargs: Any) -> None:  # noqa: ANN401
        await super().save(*args, **kwargs)
        await self._when_saved()
        if self._problem is not None:
            raise self._problem


@pytest.mark.parametrize("problem", [None, VectorStoreError(), KilledError()])
async def test_vectors_that_arrive_after_the_deletion_are_removed_by_their_writer(
    world: World, owner: UUID, read_logs: ReadLogs, problem: BaseException | None
) -> None:
    """The worker has lost its lock (this world has none), and the document is deleted
    while a write is on its way. Its clean-up can be over before the write arrives, so
    the worker asks again after every write, also after one that seemed to fail."""
    world.with_locks = False
    document = await world.add_document(owner)

    async def delete_meanwhile() -> None:
        if (await record_of(world, document)) is None:
            await delete_row(world, document)

    store = SlowStore(world, delete_meanwhile, problem)
    if isinstance(problem, KilledError):
        with pytest.raises(KilledError):
            await world.run(document, store)
    else:
        await world.run(document, store)

    assert await world.vectors(document) == {}
    assert len(world.openai.requests) == 1  # it stopped after the first batch
    assert "ingestion_write_undone" in [line["event"] for line in read_logs()]


async def test_thumbnail_that_arrives_after_the_deletion_is_removed_by_its_writer(
    world: World, owner: UUID, tmp_path: Path
) -> None:
    world.with_locks = False
    document = await world.add_document(owner, make_image(), ContentType.IMAGE)

    class SlowStorage(LocalStorage):
        async def save(self, key: str, source: Path) -> None:
            await super().save(key, source)
            await delete_row(world, document)

    world.storage = SlowStorage(tmp_path / "uploads")
    await world.run(document)

    assert not await world.storage.anything_left(thumbnail_key(document.storage_key))
    assert world.vision.requests == []


# --- Problems, and trying again ---


async def test_chromadb_problem_keeps_the_row_and_the_next_attempt_succeeds(
    world: World, document: Document, read_logs: ReadLogs
) -> None:
    await delete_row(world, document)

    await cleaner(world, FailingStore(world, VectorStoreError())).clean(document.id)

    assert await state_of(world, document) == ("pending", 1, "vectors_unavailable")
    assert await what_is_left(world, document) == EVERYTHING
    assert 50 < await seconds_until_due(world, document) <= 60
    [line] = [line for line in read_logs() if line["event"] == "document_cleanup_postponed"]
    assert (line["reason"], line["attempt"], line["retry_in_seconds"]) == (
        "vectors_unavailable",
        1,
        60,
    )
    assert await lock_is_free(world, document)

    await make_due(world, document)
    await cleaner(world).clean(document.id)

    assert await what_is_left(world, document) == NOTHING
    assert await state_of(world, document) == ("confirming", 0, None)


async def test_storage_problem_keeps_the_row_and_the_next_attempt_succeeds(
    world: World, document: Document, tmp_path: Path
) -> None:
    await delete_row(world, document)

    await cleaner(world, storage=FailingStorage(tmp_path / "uploads")).clean(document.id)

    assert await state_of(world, document) == ("pending", 1, "storage_unavailable")
    # The vectors went first. Removing them again will find none, which is fine.
    assert await what_is_left(world, document) == {"vectors": 0, "file": True, "thumbnail": True}

    await make_due(world, document)
    await cleaner(world).clean(document.id)

    assert await what_is_left(world, document) == NOTHING


async def test_every_failure_waits_longer_and_the_tenth_is_the_last(
    world: World, document: Document, read_logs: ReadLogs
) -> None:
    await delete_row(world, document)
    broken = FailingStore(world, VectorStoreError())

    for attempt in range(1, MAX_ATTEMPTS + 1):
        await cleaner(world, broken).clean(document.id)
        wait = await seconds_until_due(world, document)
        expected = retry_delay(attempt).total_seconds()
        assert expected - 10 < wait <= expected
        await make_due(world, document)

    assert await state_of(world, document) == ("failed", MAX_ATTEMPTS, "vectors_unavailable")
    [line] = [line for line in read_logs() if line["event"] == "document_cleanup_gave_up"]
    assert line["level"] == "error"
    assert (line["document_id"], line["user_id"]) == (str(document.id), str(document.owner_id))
    assert (line["reason"], line["attempts"]) == ("vectors_unavailable", MAX_ATTEMPTS)

    # Nothing tries again by itself, even with ChromaDB back. The row stays to be seen.
    queue = FakeQueue()
    await cleaner(world).queue_due(queue)
    await cleaner(world).clean(document.id)

    assert queue.cleaned == []
    assert await state_of(world, document) == ("failed", MAX_ATTEMPTS, "vectors_unavailable")
    assert await what_is_left(world, document) == EVERYTHING


def test_waiting_times_double_up_to_an_hour() -> None:
    minutes = [retry_delay(attempt).total_seconds() / 60 for attempt in range(1, MAX_ATTEMPTS + 1)]

    assert minutes == [1, 2, 4, 8, 16, 32, 60, 60, 60, 60]


async def test_unknown_problem_is_recorded_without_its_text(
    world: World, document: Document, read_logs: ReadLogs
) -> None:
    await delete_row(world, document)
    broken = FailingStore(world, RuntimeError("the private text of a document"))

    await cleaner(world, broken).clean(document.id)

    assert await state_of(world, document) == ("pending", 1, "unexpected")
    [line] = [line for line in read_logs() if line["event"] == "document_cleanup_attempt_failed"]
    assert line["error_type"] == "RuntimeError"
    assert await lock_is_free(world, document)


async def test_attempt_that_takes_too_long_ends_itself(
    world: World, document: Document, monkeypatch: pytest.MonkeyPatch
) -> None:
    await delete_row(world, document)
    monkeypatch.setattr(cleanup_module, "ATTEMPT_DURATION", timedelta(seconds=0.2))
    store = PausedStore(world, "delete_document")  # never goes on

    await cleaner(world, store).clean(document.id)

    assert await state_of(world, document) == ("pending", 1, "too_slow")
    assert await lock_is_free(world, document)


# --- Crashes, restarts and lost jobs ---


async def test_killed_worker_leaves_the_row_for_the_next_one(
    world: World, document: Document
) -> None:
    await delete_row(world, document)

    with pytest.raises(KilledError):
        await cleaner(world, FailingStore(world, KilledError())).clean(document.id)

    # Nothing was recorded but the start. The attempt is counted, and the row is due again
    # when its lease ends.
    assert await state_of(world, document) == ("pending", 1, None)
    wait = await seconds_until_due(world, document)
    assert LEASE.total_seconds() - 10 < wait <= LEASE.total_seconds()
    assert await lock_is_free(world, document)

    await cleaner(world).clean(document.id)  # another worker, too early
    assert await what_is_left(world, document) == EVERYTHING

    await make_due(world, document)
    await cleaner(world).clean(document.id)
    assert await what_is_left(world, document) == NOTHING


async def test_row_that_kills_every_worker_is_given_up_in_the_end(
    world: World, document: Document, read_logs: ReadLogs
) -> None:
    await delete_row(world, document)
    for _ in range(MAX_ATTEMPTS):
        with pytest.raises(KilledError):
            await cleaner(world, FailingStore(world, KilledError())).clean(document.id)
        await make_due(world, document)

    await cleaner(world).clean(document.id)  # no eleventh attempt
    assert await what_is_left(world, document) == EVERYTHING
    queue = FakeQueue()
    await cleaner(world).queue_due(queue)

    assert queue.cleaned == []
    assert await state_of(world, document) == ("failed", MAX_ATTEMPTS, "worker_crashed")
    [line] = [line for line in read_logs() if line["event"] == "document_cleanup_gave_up"]
    assert (line["level"], line["reason"]) == ("error", "worker_crashed")
    assert line["document_id"] == str(document.id)


async def test_stopping_the_worker_gives_the_row_back(world: World, document: Document) -> None:
    await delete_row(world, document)
    store = PausedStore(world, "delete_document")
    attempt = asyncio.create_task(cleaner(world, store).clean(document.id))
    await store.reached.wait()

    attempt.cancel()
    with pytest.raises(asyncio.CancelledError):
        await attempt

    # That was not the fault of the clean-up: the attempt does not count, and it is due now.
    assert await state_of(world, document) == ("pending", 0, None)
    assert await seconds_until_due(world, document) <= 0
    assert await lock_is_free(world, document)


async def test_only_one_of_five_workers_cleans(
    world: World, document: Document, read_logs: ReadLogs
) -> None:
    await delete_row(world, document)

    await asyncio.gather(*[cleaner(world).clean(document.id) for _ in range(5)])

    assert await state_of(world, document) == ("confirming", 0, None)
    events = [line["event"] for line in read_logs()]
    assert events.count("document_cleanup_removed") == 1
    assert events.count("document_cleanup_skipped") == 4


async def test_lost_jobs_are_found_again(world: World, owner: UUID) -> None:
    """Nothing was ever queued for these rows. The worker looks for them every minute."""
    new, confirming, failed, not_due = [await world.add_document(owner) for _ in range(4)]
    for document in (new, confirming, failed, not_due):
        await delete_row(world, document)
    await cleaner(world).clean(not_due.id)  # due again in a minute
    await cleaner(world).clean(confirming.id)
    await make_due(world, confirming)
    async with world.sessions() as session:
        await session.execute(
            update(DocumentDeletion)
            .where(DocumentDeletion.document_id == failed.id)
            .values(status=DeletionStatus.FAILED)
        )
        await session.commit()
    queue = FakeQueue()

    await cleaner(world).queue_due(queue)

    assert set(queue.cleaned) == {new.id, confirming.id}


async def test_rows_survive_without_their_owner(world: World, document: Document) -> None:
    """Deleting a user deletes their documents. The clean-up must still know what to remove."""
    await delete_row(world, document)
    async with world.sessions() as session:
        await session.execute(text("DELETE FROM users WHERE id = :id"), {"id": document.owner_id})
        await session.commit()

    await cleaner(world).clean(document.id)

    assert await what_is_left(world, document) == NOTHING
    async with world.sessions() as session:
        assert (await session.scalars(select(DocumentDeletion.document_id))).all() == [document.id]
