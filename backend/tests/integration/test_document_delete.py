"""Deleting documents through the API, with the real PostgreSQL, ChromaDB and storage.

What the worker does afterwards is in test_document_cleanup.py. Here: who may delete,
what is gone at once, what stays, and what happens when something else runs at that moment.
"""

import asyncio
from collections.abc import AsyncIterator
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncEngine

from app.api.dependencies import get_document_service
from app.core.config import get_settings
from app.ingestion.limits import PdfLimits
from app.ingestion.pdf import PdfChunk
from app.llm.tracing import LLMTracer
from app.main import create_app
from app.models import (
    ChatSession,
    Chunk,
    DeletionStatus,
    Document,
    DocumentDeletion,
    DocumentStatus,
    Message,
    MessageRole,
    User,
)
from app.repositories.document_deletion import DocumentDeletionRepository
from app.services import ingestion as ingestion_module
from app.services.answer_cache import AnswerCache
from app.services.cost_guard import CostGuard
from app.services.documents import UPLOAD_GRACE, DocumentNotFoundError, DocumentService
from app.services.embeddings import EmbeddingService
from app.services.media_texts import MediaTexts, TextKey
from app.services.retrieval import RetrievalService
from app.storage.local import LocalStorage
from app.vectorstore.chroma import ChromaStore, FoundChunk
from tests.conftest import ReadLogs
from tests.files import PDF
from tests.integration.conftest import Sessions
from tests.integration.ingestion_world import PausedStore, World, numbered
from tests.integration.test_document_cleanup import (
    NOTHING,
    VERIFIED,
    KilledError,
    cleaner,
    make_due,
    record_of,
    seconds_until_due,
    state_of,
    what_is_left,
)
from tests.integration.test_documents import URL, FakeQueue, Headers, login, upload
from tests.llm_fakes import FakeEmbeddings

pytestmark = pytest.mark.integration


@pytest.fixture
def storage(tmp_path: Path) -> LocalStorage:
    return LocalStorage(tmp_path / "uploads")


@pytest.fixture
def queue() -> FakeQueue:
    return FakeQueue()


def make_service(
    sessions: Sessions, storage: LocalStorage, queue: FakeQueue, **settings: int
) -> DocumentService:
    changed = get_settings().model_copy(update={"max_upload_mb": 1} | settings)
    return DocumentService(sessions, storage, queue, changed)


@pytest.fixture
def service(sessions: Sessions, storage: LocalStorage, queue: FakeQueue) -> DocumentService:
    return make_service(sessions, storage, queue)


@pytest.fixture
def api(engine: AsyncEngine, sessions: Sessions, service: DocumentService) -> FastAPI:
    api = create_app()
    api.state.engine, api.state.session_factory = engine, sessions
    api.dependency_overrides[get_document_service] = lambda: service
    return api


@pytest.fixture
async def client(api: FastAPI) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=api, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


@pytest.fixture
async def alice(client: AsyncClient) -> Headers:
    return await login(client, "alice@example.com")


@pytest.fixture
async def bob(client: AsyncClient) -> Headers:
    return await login(client, "bob@example.com")


@pytest.fixture
async def alice_id(alice: Headers, sessions: Sessions) -> UUID:
    async with sessions() as session:
        found = await session.scalars(select(User.id).where(User.email == "alice@example.com"))
        user_id: UUID = found.one()
    return user_id


@pytest.fixture
def world(
    sessions: Sessions,
    storage: LocalStorage,
    tmp_path: Path,
    collection: Any,  # noqa: ANN401
    monkeypatch: pytest.MonkeyPatch,
) -> World:
    """The worker's side: processing and cleaning up, on the same storage as the API."""
    world = World(
        sessions, storage, tmp_path, FakeEmbeddings(), collection, numbered(5), with_locks=True
    )

    async def fake_extract(path: Path, limits: PdfLimits) -> list[PdfChunk]:
        assert not isinstance(world.pdf, Exception)
        return world.pdf

    monkeypatch.setattr(ingestion_module, "extract_chunks", fake_extract)
    monkeypatch.setattr(ingestion_module, "BATCH_SIZE", 2)
    return world


async def documents_of(sessions: Sessions) -> list[Document]:
    async with sessions() as session:
        return list(await session.scalars(select(Document).order_by(Document.created_at)))


async def cleanups_of(sessions: Sessions) -> list[DocumentDeletion]:
    async with sessions() as session:
        return list(await session.scalars(select(DocumentDeletion)))


async def set_status(sessions: Sessions, document_id: UUID, status: DocumentStatus) -> None:
    """With what the table demands of a document in that status."""
    is_claimed = status in (DocumentStatus.PROCESSING, DocumentStatus.READY)
    async with sessions() as session:
        await session.execute(
            update(Document)
            .where(Document.id == document_id)
            .values(
                status=status,
                claim_id=uuid4() if is_claimed else None,
                claimed_until=func.now() if status is DocumentStatus.PROCESSING else None,
            )
        )
        await session.commit()


async def clean_up(world: World, document_id: UUID) -> None:
    """Both visits of the worker: remove, and look again."""
    await cleaner(world).clean(document_id)
    async with world.sessions() as session:
        await session.execute(
            update(DocumentDeletion)
            .where(DocumentDeletion.document_id == document_id)
            .values(next_attempt_at=DocumentDeletion.created_at)
        )
        await session.commit()
    await cleaner(world).clean(document_id)


# --- Who may delete, and what is gone at once ---


async def test_deleted_document_is_gone_from_the_app_at_once(
    client: AsyncClient,
    alice: Headers,
    sessions: Sessions,
    storage: LocalStorage,
    queue: FakeQueue,
    read_logs: ReadLogs,
) -> None:
    created = (await upload(client, alice, name="private name.pdf")).json()
    url = f"{URL}/{created['id']}"

    response = await client.delete(url, headers=alice)

    assert (response.status_code, response.content) == (204, b"")
    for path in ("", "/thumbnail", "/video"):
        gone = await client.get(url + path, headers=alice)
        assert (gone.status_code, gone.json()["code"]) == (404, "document_not_found"), path
    listed = (await client.get(URL, headers=alice)).json()
    assert (listed["items"], listed["total"]) == ([], 0)
    assert (await client.delete(url, headers=alice)).status_code == 404  # no second time

    assert await documents_of(sessions) == []
    # What is left outside PostgreSQL is written down in the same transaction.
    [record] = await cleanups_of(sessions)
    assert (record.document_id, record.status, record.attempts) == (
        UUID(created["id"]),
        DeletionStatus.PENDING,
        0,
    )
    assert record.storage_key == f"{record.owner_id}/{created['id']}"
    # The file is still on the disk at this moment. A worker removes it, and it is told so.
    assert await storage.exists(record.storage_key)
    assert queue.cleaned == [UUID(created["id"])]
    [line] = [line for line in read_logs() if line["event"] == "document_deleted"]
    assert (line["document_id"], line["user_id"]) == (created["id"], str(record.owner_id))
    assert "private name" not in str(line)


async def test_document_of_somebody_else_cannot_be_deleted_or_even_found(
    client: AsyncClient, alice: Headers, bob: Headers, sessions: Sessions, queue: FakeQueue
) -> None:
    created = (await upload(client, alice)).json()
    url = f"{URL}/{created['id']}"

    of_alice = await client.delete(url, headers=bob)
    unknown = await client.delete(f"{URL}/{uuid4()}", headers=bob)

    # The same answer for both, so Bob cannot find out which documents exist.
    assert of_alice.status_code == unknown.status_code == 404
    assert of_alice.json() | {"request_id": ""} == unknown.json() | {"request_id": ""}
    assert (await client.get(url, headers=alice)).status_code == 200
    assert await cleanups_of(sessions) == []
    assert queue.cleaned == []


async def test_delete_needs_a_login(
    client: AsyncClient, alice: Headers, sessions: Sessions
) -> None:
    created = (await upload(client, alice)).json()
    url = f"{URL}/{created['id']}"

    answers = [
        await client.delete(url),
        await client.delete(url, headers={"Authorization": "Bearer nonsense"}),
    ]

    assert [answer.status_code for answer in answers] == [401, 401]
    assert len(await documents_of(sessions)) == 1


@pytest.mark.parametrize("status", list(DocumentStatus))
async def test_document_in_any_status_can_be_deleted(
    client: AsyncClient, alice: Headers, sessions: Sessions, status: DocumentStatus
) -> None:
    created = (await upload(client, alice)).json()
    await set_status(sessions, UUID(created["id"]), status)

    response = await client.delete(f"{URL}/{created['id']}", headers=alice)

    assert response.status_code == 204
    assert await documents_of(sessions) == []
    assert len(await cleanups_of(sessions)) == 1


async def test_deleting_makes_room_under_the_limit(
    api: FastAPI,
    client: AsyncClient,
    alice: Headers,
    sessions: Sessions,
    storage: LocalStorage,
    queue: FakeQueue,
) -> None:
    limited = make_service(sessions, storage, queue, max_documents_per_user=1)
    api.dependency_overrides[get_document_service] = lambda: limited
    first = (await upload(client, alice, PDF + b"%1", "1.pdf")).json()
    assert (await upload(client, alice, PDF + b"%2", "2.pdf")).status_code == 409

    assert (await client.delete(f"{URL}/{first['id']}", headers=alice)).status_code == 204

    assert (await upload(client, alice, PDF + b"%2", "2.pdf")).status_code == 201


async def test_same_file_after_a_deletion_is_a_new_document_that_the_old_cleanup_cannot_touch(
    client: AsyncClient, alice: Headers, sessions: Sessions, storage: LocalStorage, world: World
) -> None:
    old = (await upload(client, alice)).json()
    await client.delete(f"{URL}/{old['id']}", headers=alice)

    response = await upload(client, alice)  # the same bytes

    new = response.json()
    assert response.status_code == 201  # not "you have this file already"
    assert new["id"] != old["id"]
    [document] = await documents_of(sessions)
    assert document.storage_key != f"{document.owner_id}/{old['id']}"

    await clean_up(world, UUID(old["id"]))

    assert not await storage.anything_left(f"{document.owner_id}/{old['id']}")
    assert await storage.exists(document.storage_key)
    assert (await client.get(f"{URL}/{new['id']}", headers=alice)).status_code == 200


# --- Search, summaries and the cache. Chats stay as they are. ---


def searcher(world: World, store: ChromaStore | None = None) -> RetrievalService:
    guard = CostGuard(world.sessions, Decimal(1))
    embeddings = EmbeddingService(
        world.openai.embeddings(), LLMTracer(None, capture_content=False), guard
    )
    return RetrievalService(world.sessions, embeddings, store or world.store())


async def test_chunks_texts_and_search_are_gone_at_once_and_old_answers_stay(
    world: World, service: DocumentService, alice_id: UUID
) -> None:
    document = await world.add_document(alice_id)
    kept = await world.add_document(alice_id)
    await world.run(document)
    await world.run(kept)
    texts = MediaTexts(world.sessions)
    key = TextKey("a" * 64, "gpt-6-luna", "summarize_document@1")
    await texts.save(document.id, key, "A saved summary.")
    sources = [{"document_id": str(document.id), "filename": "report.pdf", "page": 1}]
    async with world.sessions() as session:
        chat = ChatSession(user_id=alice_id, title="About the report")
        session.add(chat)
        await session.flush()
        session.add(
            Message(
                session_id=chat.id,
                role=MessageRole.ASSISTANT,
                content="The report says 42 [1].",
                sources=sources,
            )
        )
        await session.commit()
    search = searcher(world)
    index_of_document = (await world.read(document)).claim_id
    assert index_of_document is not None
    before = await search.ready_indexes(alice_id)
    assert len(await search.search(alice_id, "What does it say?")) == 5

    await service.delete(alice_id, document.id)

    # PostgreSQL has forgotten the document, and everything that hangs on it.
    async with world.sessions() as session:
        chunks = await session.scalars(select(Chunk.document_id).distinct())
        assert chunks.all() == [kept.id]
    assert await texts.find(alice_id, document.id, key) is None
    assert not await texts.document_is_ready(alice_id, document.id, index_of_document)
    # ChromaDB still has its vectors, but the search does not ask for them any more.
    assert len(await world.vectors(document)) == 5
    found = await search.search(alice_id, "What does it say?")
    assert {passage.document_id for passage in found} == {kept.id}
    # The answer cache names the documents in its key: no old answer fits any more.
    after = await search.ready_indexes(alice_id)
    assert (len(before), after) == (2, [(await world.read(kept)).claim_id])
    cache = AnswerCache(None, ttl_seconds=60, timeout=0.5)  # type: ignore[arg-type]
    question = "What does it say?"
    assert cache.key(alice_id, question, indexes=before, settings={}) != cache.key(
        alice_id, question, indexes=after, settings={}
    )
    # The old answer and its sources are untouched.
    async with world.sessions() as session:
        [message] = (await session.scalars(select(Message))).all()
    assert (message.content, message.sources) == ("The report says 42 [1].", sources)

    await clean_up(world, document.id)
    assert await what_is_left(world, document) == NOTHING
    assert len(await world.vectors(kept)) == 5


async def test_last_document_deleted_means_nothing_is_searched_or_cached(
    world: World, service: DocumentService, alice_id: UUID
) -> None:
    document = await world.add_document(alice_id)
    await world.run(document)
    requests = len(world.openai.requests)

    await service.delete(alice_id, document.id)

    search = searcher(world)
    assert await search.ready_indexes(alice_id) == []  # the chat caches nothing then
    assert await search.search(alice_id, "What does it say?") == []
    assert len(world.openai.requests) == requests  # and no embedding was bought


async def test_search_that_runs_during_a_deletion_shows_nothing_of_the_document(
    world: World, service: DocumentService, alice_id: UUID, read_logs: ReadLogs
) -> None:
    """ChromaDB has answered already. PostgreSQL is asked about every passage after that."""
    document = await world.add_document(alice_id)
    await world.run(document)

    class DeletedMeanwhile(ChromaStore):
        async def search(self, *args: Any, **kwargs: Any) -> list[FoundChunk]:  # noqa: ANN401
            found = await super().search(*args, **kwargs)
            assert len(found) == 5
            await service.delete(alice_id, document.id)
            return found

    store = DeletedMeanwhile(world.chroma_url, world.collection.name)

    assert await searcher(world, store).search(alice_id, "What does it say?") == []
    [line] = [line for line in read_logs() if line["event"] == "vectors_not_confirmed"]
    assert line["number"] == 5


async def test_summary_is_only_for_a_document_that_is_still_there(
    world: World, service: DocumentService, alice_id: UUID, bob: Headers, sessions: Sessions
) -> None:
    document = await world.add_document(alice_id)
    await world.run(document)
    index_id = (await world.read(document)).claim_id
    assert index_id is not None
    texts = MediaTexts(sessions)
    async with sessions() as session:
        bob_id = (await session.scalars(select(User.id).where(User.id != alice_id))).one()

    assert await texts.document_is_ready(alice_id, document.id, index_id)
    assert not await texts.document_is_ready(bob_id, document.id, index_id)
    assert not await texts.document_is_ready(alice_id, document.id, uuid4())  # an old index

    await service.delete(alice_id, document.id)

    assert not await texts.document_is_ready(alice_id, document.id, index_id)


# --- At the same moment ---


async def test_ten_deletes_at_once_delete_once(
    client: AsyncClient, alice: Headers, sessions: Sessions, queue: FakeQueue
) -> None:
    created = (await upload(client, alice)).json()
    url = f"{URL}/{created['id']}"

    answers = await asyncio.gather(*[client.delete(url, headers=alice) for _ in range(10)])

    assert sorted(answer.status_code for answer in answers) == [204] + [404] * 9
    assert len(await cleanups_of(sessions)) == 1
    assert queue.cleaned == [UUID(created["id"])]


async def test_document_deleted_while_it_is_processed_leaves_nothing_behind(
    world: World, service: DocumentService, alice_id: UUID
) -> None:
    document = await world.add_document(alice_id)
    store = PausedStore(world, "save", call=2)
    processing = asyncio.create_task(world.run(document, store))
    await store.reached.wait()  # two vectors are saved, two more are on their way

    await service.delete(alice_id, document.id)
    await cleaner(world).clean(document.id)  # the worker is still busy: nothing is touched
    assert await state_of(world, document) == ("pending", 1, "document_busy")
    store.go_on.set()
    await processing

    # The worker has removed what it had written itself, and bought nothing more.
    assert await world.vectors(document) == {}
    assert len(world.openai.requests) == 2
    assert await documents_of(world.sessions) == []
    await make_due(world, document)
    await clean_up(world, document.id)
    assert await what_is_left(world, document) == NOTHING
    assert await state_of(world, document) == VERIFIED


class GatedStorage(LocalStorage):
    """Its save() waits until the test lets it go on."""

    def __init__(self, root: Path) -> None:
        super().__init__(root)
        self.started, self.go_on = asyncio.Event(), asyncio.Event()
        self.go_on.set()

    async def save(self, key: str, source: Path) -> None:
        self.started.set()
        await self.go_on.wait()
        await super().save(key, source)


async def test_deletion_waits_for_an_upload_that_is_restoring_the_file(
    api: FastAPI,
    client: AsyncClient,
    alice: Headers,
    sessions: Sessions,
    queue: FakeQueue,
    tmp_path: Path,
    world: World,
) -> None:
    """A failed document whose file got lost is repaired by uploading the file again. A
    deletion at that moment must not end before the file is saved: the clean-up would
    find nothing, and the file would arrive afterwards and stay forever."""
    storage = GatedStorage(tmp_path / "uploads")
    api.dependency_overrides[get_document_service] = lambda: make_service(sessions, storage, queue)
    created = (await upload(client, alice)).json()
    [document] = await documents_of(sessions)
    await set_status(sessions, document.id, DocumentStatus.FAILED)
    await storage.delete(document.storage_key)
    storage.started.clear()
    storage.go_on.clear()

    restoring = asyncio.create_task(upload(client, alice))
    await storage.started.wait()
    deleting = asyncio.create_task(client.delete(f"{URL}/{created['id']}", headers=alice))
    await asyncio.sleep(0.5)

    assert not deleting.done()  # it waits for the row that the upload has locked
    storage.go_on.set()
    assert ((await restoring).status_code, (await deleting).status_code) == (200, 204)
    assert await documents_of(sessions) == []
    assert await storage.exists(document.storage_key)  # saved before the deletion
    await clean_up(world, document.id)
    assert not await storage.anything_left(document.storage_key)


async def test_document_deleted_while_its_file_is_uploaded_again_becomes_a_new_document(
    client: AsyncClient,
    alice: Headers,
    alice_id: UUID,
    sessions: Sessions,
    service: DocumentService,
    storage: LocalStorage,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    old = (await upload(client, alice)).json()
    await set_status(sessions, UUID(old["id"]), DocumentStatus.FAILED)
    find = service._find_by_hash

    async def find_and_delete(owner_id: UUID, file_hash: str) -> Document | None:
        found = await find(owner_id, file_hash)
        if found is not None:
            await service.delete(owner_id, found.id)  # in another tab, at this moment
        return found

    monkeypatch.setattr(service, "_find_by_hash", find_and_delete)

    response = await upload(client, alice)

    assert response.status_code == 201
    assert response.json()["id"] != old["id"]
    [document] = await documents_of(sessions)
    assert (str(document.id), document.status) == (response.json()["id"], DocumentStatus.QUEUED)
    assert await storage.exists(document.storage_key)
    [record] = await cleanups_of(sessions)
    assert str(record.document_id) == old["id"]


# --- An upload that dies. Its file must not stay without a row forever. ---


async def test_upload_that_succeeds_leaves_no_announcement(
    client: AsyncClient, alice: Headers, sessions: Sessions
) -> None:
    assert (await upload(client, alice)).status_code == 201

    assert await cleanups_of(sessions) == []


@pytest.mark.parametrize("dies", ["after the file is saved", "while the file is copied"])
async def test_file_of_an_upload_that_died_is_removed_by_the_worker(
    sessions: Sessions,
    queue: FakeQueue,
    alice_id: UUID,
    tmp_path: Path,
    world: World,
    monkeypatch: pytest.MonkeyPatch,
    dies: str,
) -> None:
    """Like a server that loses power. No code of ours gets the chance to tidy up."""

    class DyingStorage(LocalStorage):
        async def save(self, key: str, source: Path) -> None:
            if dies == "while the file is copied":
                folder = tmp_path / "uploads" / key.split("/")[0]
                folder.mkdir(parents=True, exist_ok=True)
                (folder / f"{key.split('/')[1]}.0123abcd.part").write_bytes(b"half")
                raise KilledError
            await super().save(key, source)

    service = make_service(sessions, DyingStorage(tmp_path / "uploads"), queue)

    async def die(document: Document) -> None:
        raise KilledError

    monkeypatch.setattr(service, "_save_row", die)

    with pytest.raises(KilledError):
        await service.upload(alice_id, "a.pdf", BytesIO(PDF))

    assert await documents_of(sessions) == []
    [record] = await cleanups_of(sessions)
    document = Document(id=record.document_id, owner_id=alice_id, storage_key=record.storage_key)
    assert await world.storage.anything_left(record.storage_key)
    # The worker waits: for all it knows, the upload is still running.
    assert (record.status, record.attempts) == (DeletionStatus.PENDING, 0)
    grace = UPLOAD_GRACE.total_seconds()
    assert grace - 30 < await seconds_until_due(world, document) <= grace
    await cleaner(world).clean(record.document_id)
    assert await world.storage.anything_left(record.storage_key)

    await make_due(world, document)
    await cleaner(world).clean(record.document_id)

    assert not await world.storage.anything_left(record.storage_key)
    assert await state_of(world, document) == ("confirming", 0, None)


async def test_upload_that_the_cleanup_has_overtaken_is_refused_and_leaves_nothing(
    api: FastAPI,
    client: AsyncClient,
    alice: Headers,
    sessions: Sessions,
    queue: FakeQueue,
    tmp_path: Path,
    world: World,
) -> None:
    """An upload that is slower than its grace. The worker has removed the file, so the
    document must not be saved: it would have no file."""

    class OvertakenStorage(LocalStorage):
        async def save(self, key: str, source: Path) -> None:
            await super().save(key, source)
            document_id = UUID(key.split("/")[1])
            async with sessions() as session:
                await session.execute(
                    update(DocumentDeletion)
                    .where(DocumentDeletion.document_id == document_id)
                    .values(next_attempt_at=DocumentDeletion.created_at)
                )
                await session.commit()
            await cleaner(world).clean(document_id)

    storage = OvertakenStorage(tmp_path / "uploads")
    api.dependency_overrides[get_document_service] = lambda: make_service(sessions, storage, queue)

    response = await upload(client, alice)

    assert (response.status_code, response.json()["code"]) == (503, "upload_too_slow")
    assert await documents_of(sessions) == []
    [record] = await cleanups_of(sessions)
    assert not await storage.anything_left(record.storage_key)
    assert queue.queued == []
    # Nothing is broken: the user tries again, and it works.
    api.dependency_overrides[get_document_service] = lambda: make_service(
        sessions, world.storage, queue
    )
    assert (await upload(client, alice)).status_code == 201


async def test_announcement_can_only_be_taken_back_before_a_worker_has_started(
    sessions: Sessions,
) -> None:
    owner = uuid4()

    async def announce() -> UUID:
        document_id = uuid4()
        async with sessions() as session:
            await DocumentDeletionRepository(session).announce(
                owner, document_id, f"{owner}/{document_id}", UPLOAD_GRACE
            )
            await session.commit()
        return document_id

    async def make_it_due(document_id: UUID) -> None:
        async with sessions() as session:
            await session.execute(
                update(DocumentDeletion)
                .where(DocumentDeletion.document_id == document_id)
                .values(next_attempt_at=DocumentDeletion.created_at)
            )
            await session.commit()

    async def take_back(document_id: UUID) -> bool:
        async with sessions() as session:
            taken = await DocumentDeletionRepository(session).take_back(document_id)
            await session.commit()
        return taken

    in_time, too_late, started, given_back = [await announce() for _ in range(4)]
    await make_it_due(too_late)
    for document_id in (started, given_back):
        await make_it_due(document_id)
        async with sessions() as session:
            repository = DocumentDeletionRepository(session)
            assert await repository.take(document_id, UPLOAD_GRACE, 10) is not None
            if document_id == given_back:
                # A worker that was stopped. It may have removed the file before.
                await repository.give_back(document_id)
            await session.commit()

    assert await take_back(in_time)
    assert not await take_back(in_time)  # there is nothing to take back twice
    assert [await take_back(document_id) for document_id in (too_late, started, given_back)] == [
        False,
        False,
        False,
    ]
    assert len(await cleanups_of(sessions)) == 3


async def test_service_refuses_to_delete_for_another_owner(
    service: DocumentService, world: World, alice_id: UUID
) -> None:
    """The route passes the owner from the login. The service filters by it itself."""
    document = await world.add_document(alice_id)

    with pytest.raises(DocumentNotFoundError):
        await service.delete(uuid4(), document.id)

    assert await record_of(world, document) is None
    assert len(await documents_of(world.sessions)) == 1
