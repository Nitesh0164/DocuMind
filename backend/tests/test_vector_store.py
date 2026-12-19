"""Unit tests for the code that talks to ChromaDB, with a fake collection.

tests/integration/test_ingestion.py covers the same class with the real server.
"""

import asyncio
from dataclasses import replace
from typing import Any
from uuid import uuid4

import chromadb
import httpx
import pytest
from pydantic import HttpUrl

from app.vectorstore import chroma
from app.vectorstore.chroma import ChromaStore, ChunkText, Index, VectorStoreError
from tests.conftest import ReadLogs

INDEX = Index(uuid4(), uuid4(), uuid4(), "report.pdf", "pdf", "model-1")
CHUNKS = [ChunkText(0, 1, "Private cats"), ChunkText(1, 2, "Private dogs")]
OWNER = {"owner_id": str(INDEX.owner_id)}
DOCUMENT = {"doc_id": str(INDEX.document_id)}


class FakeCollection:
    """Remembers every request, and answers with what a test has chosen."""

    def __init__(self) -> None:
        self.requests: list[tuple[str, dict[str, Any]]] = []
        self.answer: dict[str, Any] = {
            "ids": [],
            "metadatas": [],
            "documents": [],
            "embeddings": [],
        }
        self.problem: Exception | None = None
        self.delay = 0.0

    async def _handle(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        self.requests.append((name, arguments))
        await asyncio.sleep(self.delay)
        if self.problem:
            raise self.problem
        return self.answer

    async def get(self, **arguments: Any) -> dict[str, Any]:  # noqa: ANN401
        return await self._handle("get", arguments)

    async def upsert(self, **arguments: Any) -> None:  # noqa: ANN401
        await self._handle("upsert", arguments)

    async def delete(self, **arguments: Any) -> None:  # noqa: ANN401
        await self._handle("delete", arguments)


class FakeClient:
    def __init__(self, collection: FakeCollection) -> None:
        self.collection = collection
        self.lookups: list[str] = []

    async def get_or_create_collection(self, name: str, **options: object) -> FakeCollection:
        self.lookups.append(name)
        return self.collection


@pytest.fixture
def collection() -> FakeCollection:
    return FakeCollection()


@pytest.fixture
def client(collection: FakeCollection, monkeypatch: pytest.MonkeyPatch) -> FakeClient:
    client = FakeClient(collection)

    async def connect(**options: object) -> FakeClient:
        return client

    monkeypatch.setattr(chromadb, "AsyncHttpClient", connect)
    return client


@pytest.fixture
def store(client: FakeClient) -> ChromaStore:
    return ChromaStore(HttpUrl("http://chroma.test:8000"), "chunks")


async def saved(store: ChromaStore, collection: FakeCollection) -> dict[str, Any]:
    """Save the chunks, and return them the way ChromaDB would."""
    await store.save(INDEX, CHUNKS, [[0.1], [0.2]])
    _, arguments = collection.requests.pop()
    return arguments


async def test_every_saved_vector_names_its_owner_and_document(
    store: ChromaStore, collection: FakeCollection
) -> None:
    arguments = await saved(store, collection)

    assert arguments["ids"] == [str(INDEX.chunk_id(0)), str(INDEX.chunk_id(1))]
    for metadata in arguments["metadatas"]:
        assert metadata.items() >= (OWNER | DOCUMENT).items()
        assert metadata["index_id"] == str(INDEX.id)


async def test_every_read_and_delete_is_limited_to_owner_and_document(
    store: ChromaStore, collection: FakeCollection
) -> None:
    owner_id, document_id = INDEX.owner_id, INDEX.document_id

    await store.find_existing(owner_id, document_id, "model-1")
    await store.is_complete(INDEX, CHUNKS)
    await store.delete_indexes(owner_id, document_id, [INDEX.id])
    with pytest.raises(VectorStoreError):  # the vector is missing
        await store.load_vectors(owner_id, document_id, [INDEX.chunk_id(0)])

    assert [name for name, _ in collection.requests] == ["get", "get", "delete", "get"]
    for _, arguments in collection.requests:
        conditions = arguments["where"]["$and"]
        assert OWNER in conditions
        assert DOCUMENT in conditions


async def test_nothing_is_deleted_without_a_list(
    store: ChromaStore, collection: FakeCollection
) -> None:
    await store.delete_indexes(INDEX.owner_id, INDEX.document_id, [])

    assert collection.requests == []


async def test_index_is_complete_only_if_everything_is_equal(
    store: ChromaStore, collection: FakeCollection
) -> None:
    collection.answer = await saved(store, collection)
    assert await store.is_complete(INDEX, CHUNKS)

    assert not await store.is_complete(INDEX, CHUNKS[:1])
    assert not await store.is_complete(INDEX, [CHUNKS[0], ChunkText(1, 3, "Private dogs")])
    assert not await store.is_complete(INDEX, [CHUNKS[0], ChunkText(1, 2, "Other")])


async def test_image_is_saved_without_a_page(
    store: ChromaStore, collection: FakeCollection
) -> None:
    """ChromaDB refuses None. And nothing may change for PDFs, whose vectors exist already."""
    await store.save(replace(INDEX, type="image"), [ChunkText(0, None, "A cat")], [[0.5]])
    await store.save(INDEX, [ChunkText(0, 1, "A cat")], [[0.5]])

    [image], [pdf] = (arguments["metadatas"] for _, arguments in collection.requests)
    assert image == {name: value for name, value in pdf.items() if name != "page"} | {
        "type": "image"
    }
    assert (pdf["type"], pdf["page"]) == ("pdf", 1)


async def test_existing_vectors_count_only_for_the_same_model(
    store: ChromaStore, collection: FakeCollection
) -> None:
    collection.answer = await saved(store, collection)
    collection.answer["metadatas"][1]["embedding_model"] = "model-2"

    found = await store.find_existing(INDEX.owner_id, INDEX.document_id, "model-1")

    assert found.by_text_hash == {CHUNKS[0].text_hash: INDEX.chunk_id(0)}
    assert found.index_ids == {INDEX.id}


async def test_vectors_are_loaded(store: ChromaStore, collection: FakeCollection) -> None:
    collection.answer = await saved(store, collection)
    ids = [INDEX.chunk_id(0), INDEX.chunk_id(1)]

    vectors = await store.load_vectors(INDEX.owner_id, INDEX.document_id, ids)

    assert vectors == {ids[0]: [0.1], ids[1]: [0.2]}


@pytest.mark.parametrize(
    "problem", [httpx.ConnectError("Private cats"), ValueError("Private cats"), OSError()]
)
async def test_problem_is_reported_without_document_text(
    store: ChromaStore,
    client: FakeClient,
    collection: FakeCollection,
    read_logs: ReadLogs,
    problem: Exception,
) -> None:
    collection.problem = problem
    with pytest.raises(VectorStoreError) as raised:
        await store.save(INDEX, CHUNKS, [[0.1], [0.2]])
    assert "Private" not in f"{raised.value!r} {read_logs()}"

    collection.problem = None
    await store.save(INDEX, CHUNKS, [[0.1], [0.2]])
    assert client.lookups == ["chunks", "chunks"]  # looked up again after the problem


async def test_slow_answer_is_a_problem(
    store: ChromaStore, collection: FakeCollection, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(chroma, "_TIMEOUT_SECONDS", 0.05)
    collection.delay = 60

    with pytest.raises(VectorStoreError):
        await store.is_complete(INDEX, CHUNKS)


def test_document_text_is_not_shown_when_a_chunk_is_printed() -> None:
    assert "Private" not in repr(CHUNKS)


async def test_beginning_of_a_document_is_read_in_order_and_only_from_the_valid_index(
    store: ChromaStore, collection: FakeCollection
) -> None:
    collection.answer = {
        "ids": ["b", "a", "c"],
        "documents": ["Second", "First", "Third"],
        "metadatas": [
            {"position": 1, "page": 2},
            {"position": 0, "page": 1},
            {"position": 2, "start_seconds": 4, "end_seconds": 9.5},  # a video has no page
        ],
    }

    chunks, total = await store.load_texts(INDEX.owner_id, INDEX.document_id, INDEX.id, 40)

    assert chunks == [
        ChunkText(0, 1, "First"),
        ChunkText(1, 2, "Second"),
        ChunkText(2, None, "Third", 4.0, 9.5),
    ]
    assert total == 3
    index = [OWNER, DOCUMENT, {"index_id": str(INDEX.id)}]
    assert collection.requests == [
        # First only the IDs, to count the chunks. Then the texts of the first ones.
        ("get", {"where": {"$and": index}, "include": []}),
        (
            "get",
            {
                "where": {"$and": [*index, {"position": {"$lt": 40}}]},
                "include": ["metadatas", "documents"],
            },
        ),
    ]


async def test_reading_a_document_fails_like_every_other_request(
    store: ChromaStore, collection: FakeCollection
) -> None:
    collection.problem = httpx.ConnectError("private details")

    with pytest.raises(VectorStoreError):
        await store.load_texts(INDEX.owner_id, INDEX.document_id, INDEX.id, 40)
