"""Searching documents with the real PostgreSQL and ChromaDB. OpenAI is a fake.

In the fake, equal texts have equal vectors. So a question finds the chunk with its text.
"""

import asyncio
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from pydantic import HttpUrl
from redis.asyncio import Redis
from sqlalchemy import delete, select, update

from app.ingestion.limits import PdfLimits
from app.ingestion.pdf import PdfChunk
from app.llm.local_provider import LocalProvider
from app.llm.tokenizer import load_tokenizer
from app.llm.tracing import LLMTracer
from app.models import Chunk, Document, DocumentStatus, UsageLog
from app.schemas.chat import ChatDone, ChatText
from app.services import ingestion as ingestion_module
from app.services.answer_cache import AnswerCache
from app.services.chat import ChatService
from app.services.cost_guard import CostGuard, DailyLimitError
from app.services.embeddings import EmbeddingService
from app.services.llm import LLMService
from app.services.retrieval import RetrievalService, SearchUnavailableError
from app.storage.local import LocalStorage
from app.vectorstore.chroma import ChunkText, Index
from tests.conftest import ReadLogs
from tests.integration.conftest import REDIS_URL, Sessions
from tests.integration.ingestion_world import World
from tests.llm_fakes import FakeEmbeddings, FakeOpenAI, StreamedAnswer, fake_vector

pytestmark = pytest.mark.integration

QUESTION = "How long do cats sleep?"


def chunks(*texts: str) -> list[PdfChunk]:
    return [
        PdfChunk(page=page, text=text, tokens=load_tokenizer()(text))
        for page, text in enumerate(texts, start=1)
    ]


def service(world: World) -> RetrievalService:
    embeddings = EmbeddingService(
        world.openai.embeddings(),
        LLMTracer(None, capture_content=False),
        CostGuard(world.sessions, world.limit),
    )
    return RetrievalService(world.sessions, embeddings, world.store())


@pytest.fixture
def world(
    sessions: Sessions,
    tmp_path: Path,
    collection: Any,  # noqa: ANN401
    monkeypatch: pytest.MonkeyPatch,
) -> World:
    storage = LocalStorage(tmp_path / "uploads")
    world = World(sessions, storage, tmp_path, FakeEmbeddings(), collection, pdf=[])

    async def fake_extract(path: Path, limits: PdfLimits) -> list[PdfChunk]:
        assert isinstance(world.pdf, list)
        return world.pdf

    monkeypatch.setattr(ingestion_module, "extract_chunks", fake_extract)
    return world


@pytest.fixture
async def owner(world: World) -> UUID:
    return await world.add_user("a@example.com")


async def add_ready(world: World, owner_id: UUID, *texts: str) -> Document:
    world.pdf = chunks(*texts)
    document = await world.add_document(owner_id)
    await world.run(document)
    return await world.read(document)


async def test_best_five_passages_with_their_place(
    world: World, owner: UUID, read_logs: ReadLogs
) -> None:
    others = [f"Something else {number}" for number in range(11)]
    document = await add_ready(world, owner, *others, QUESTION)

    passages = await service(world).search(owner, QUESTION)

    assert len(passages) == 5
    best = passages[0]
    assert (best.text, best.page) == (QUESTION, 12)
    assert (best.document_id, best.filename) == (document.id, "report.pdf")
    assert len({passage.chunk_id for passage in passages}) == 5
    async with world.sessions() as session:
        usage = await session.scalar(
            select(UsageLog).where(UsageLog.operation == "question_embedding")
        )
    assert usage is not None
    assert usage.user_id == owner
    assert "cats" not in str(read_logs())


async def test_documents_of_others_are_never_found(world: World, owner: UUID) -> None:
    stranger = await world.add_user("b@example.com")
    await add_ready(world, stranger, QUESTION, "Other secret")
    mine = await add_ready(world, owner, "My own text")

    passages = await service(world).search(owner, QUESTION)

    assert [(p.document_id, p.text) for p in passages] == [(mine.id, "My own text")]


async def test_nothing_is_paid_without_ready_documents(world: World, owner: UUID) -> None:
    stranger = await world.add_user("b@example.com")
    await add_ready(world, stranger, QUESTION)
    await world.add_document(owner)  # still queued
    requests = len(world.openai.requests)

    assert await service(world).search(owner, QUESTION) == []
    assert len(world.openai.requests) == requests


async def test_only_ready_documents_are_searched(world: World, owner: UUID) -> None:
    hidden = await add_ready(world, owner, QUESTION)
    ready = await add_ready(world, owner, "Visible")
    async with world.sessions() as session:
        await session.execute(
            update(Document).where(Document.id == hidden.id).values(status=DocumentStatus.FAILED)
        )
        await session.commit()

    passages = await service(world).search(owner, QUESTION)

    assert [passage.document_id for passage in passages] == [ready.id]


async def test_leftovers_do_not_push_out_valid_passages(world: World, owner: UUID) -> None:
    """An expired worker can leave vectors behind, even with a perfect match."""
    document = await add_ready(world, owner, "Valid 1", "Valid 2")
    leftover = Index(uuid4(), owner, document.id, "report.pdf", "pdf", "text-embedding-3-small")
    vector = fake_vector(load_tokenizer()(QUESTION))
    await world.store().save(
        leftover, [ChunkText(i, 1, QUESTION) for i in range(20)], [vector] * 20
    )

    passages = await service(world).search(owner, QUESTION)

    assert {passage.text for passage in passages} == {"Valid 1", "Valid 2"}


async def test_unconfirmed_vector_is_replaced_by_the_next_one(
    world: World, owner: UUID, read_logs: ReadLogs
) -> None:
    document = await add_ready(world, owner, QUESTION, *[f"Text {n}" for n in range(7)])
    async with world.sessions() as session:
        await session.execute(
            delete(Chunk).where(Chunk.document_id == document.id, Chunk.position == 0)
        )
        await session.commit()

    passages = await service(world).search(owner, QUESTION)

    assert len(passages) == 5
    assert QUESTION not in [passage.text for passage in passages]
    assert "vectors_not_confirmed" in [line["event"] for line in read_logs()]


async def test_file_name_and_page_come_from_postgresql(world: World, owner: UUID) -> None:
    document = await add_ready(world, owner, QUESTION)
    [row] = await world.rows(document)
    metadata = (await world.collection.get(ids=[str(row.id)]))["metadatas"][0]
    await world.collection.update(
        ids=[str(row.id)], metadatas=[metadata | {"filename": "wrong.pdf", "page": 99}]
    )

    [passage] = await service(world).search(owner, QUESTION)

    assert (passage.filename, passage.page) == ("report.pdf", 1)


async def test_search_is_not_available(world: World, owner: UUID) -> None:
    await add_ready(world, owner, QUESTION)
    world.chroma_url = HttpUrl("http://127.0.0.1:9")

    with pytest.raises(SearchUnavailableError):
        await service(world).search(owner, QUESTION)


async def test_question_is_not_bought_above_the_limit(world: World, owner: UUID) -> None:
    await add_ready(world, owner, QUESTION)
    world.limit = await world.spent(owner)
    requests = len(world.openai.requests)

    with pytest.raises(DailyLimitError):
        await service(world).search(owner, QUESTION)

    assert len(world.openai.requests) == requests


async def test_question_is_answered_from_a_document(world: World, owner: UUID) -> None:
    """Everything together. Only OpenAI and the PDF program are fakes."""
    document = await add_ready(world, owner, "Dogs need walks.", QUESTION)
    openai = FakeOpenAI(StreamedAnswer("15 hours [1]", ".").response())
    llm = LLMService(
        openai.provider(),
        LLMTracer(None, capture_content=False),
        CostGuard(world.sessions, world.limit),
    )
    chat = ChatService(world.sessions, service(world), llm)

    events = [event async for event in chat.answer(owner, QUESTION, None)]

    assert events[:-1] == [ChatText(text="15 hours [1]"), ChatText(text=".")]
    done = events[-1]
    assert isinstance(done, ChatDone)
    [source] = done.sources
    assert (source.document_id, source.filename, source.page) == (document.id, "report.pdf", 2)
    assert source.chunk_id in [row.id for row in await world.rows(document)]
    assert QUESTION in str(openai.requests[0]["messages"])
    # The search for this question and its answer, but not the indexing of the document.
    async with world.sessions() as session:
        usage = (await session.scalars(select(UsageLog).order_by(UsageLog.created_at))).all()
    assert [row.operation for row in usage] == ["embedding", "question_embedding", "chat"]
    assert usage[1].request_id == usage[2].request_id != usage[0].request_id
    assert done.cost_usd == usage[1].cost_usd + usage[2].cost_usd
    assert not done.cost_is_estimate


async def test_local_answer_still_shows_what_the_search_cost(world: World, owner: UUID) -> None:
    """The local model is free. The embedding of the question is still bought from OpenAI."""
    await add_ready(world, owner, "Dogs need walks.", QUESTION)
    tracer = LLMTracer(None, capture_content=False)
    guard = CostGuard(world.sessions, world.limit)
    openai = FakeOpenAI()
    llama = FakeOpenAI(StreamedAnswer("15 hours [1].").response())
    local = LLMService(
        LocalProvider(llama.client, "documind-test", timeout=5, max_concurrent=1), tracer, guard
    )
    chat = ChatService(
        world.sessions, service(world), LLMService(openai.provider(), tracer, guard), local
    )

    events = [event async for event in chat.answer(owner, QUESTION, None, "local")]

    done = events[-1]
    assert isinstance(done, ChatDone)
    assert openai.requests == []  # no chat model of OpenAI was asked
    async with world.sessions() as session:
        usage = (await session.scalars(select(UsageLog).order_by(UsageLog.created_at))).all()
    assert [(row.operation, row.provider) for row in usage] == [
        ("embedding", "openai"),
        ("question_embedding", "openai"),
        ("chat", "local"),
    ]
    assert usage[2].cost_usd == 0
    assert done.cost_usd == usage[1].cost_usd > 0
    assert done.model == "documind-test"


async def test_local_answer_is_not_given_above_the_limit(world: World, owner: UUID) -> None:
    """The budget still decides: without money for the search, the free model is not asked."""
    await add_ready(world, owner, QUESTION)
    world.limit = await world.spent(owner)
    tracer = LLMTracer(None, capture_content=False)
    guard = CostGuard(world.sessions, world.limit)
    llama = FakeOpenAI(StreamedAnswer("15 hours [1].").response())
    local = LLMService(
        LocalProvider(llama.client, "documind-test", timeout=5, max_concurrent=1), tracer, guard
    )
    chat = ChatService(
        world.sessions, service(world), LLMService(FakeOpenAI().provider(), tracer, guard), local
    )

    with pytest.raises(DailyLimitError):
        _ = [event async for event in chat.answer(owner, QUESTION, None, "local")]

    assert llama.requests == []


async def test_question_competes_with_a_document(world: World, owner: UUID) -> None:
    """While a document has reserved the budget, the question has to wait."""
    await add_ready(world, owner, QUESTION)
    spent = await world.spent(owner)
    world.pdf = [PdfChunk(page=1, text="Long", tokens=[1] * 500)]
    document = await world.add_document(owner)
    world.limit = spent + Decimal("0.00003")  # exactly three attempts with 500 tokens
    world.openai.may_answer.clear()
    while world.openai.arrived.locked() is False:
        await world.openai.arrived.acquire()
    upload = asyncio.create_task(world.run(document))
    await world.openai.arrived.acquire()

    with pytest.raises(DailyLimitError):
        await service(world).search(owner, QUESTION)

    world.openai.may_answer.set()
    await upload
    assert await world.spent(owner) == spent + Decimal("0.00001")
    assert len(await service(world).search(owner, QUESTION)) == 2


# --- What the answer cache reads of the documents ---


async def test_ready_indexes_change_with_every_change_that_matters_and_with_no_other(
    world: World, owner: UUID
) -> None:
    retrieval = service(world)
    stranger = await world.add_user("b@example.com")
    assert await retrieval.ready_indexes(owner) == []

    first = await add_ready(world, owner, "Cats sleep.")
    assert await retrieval.ready_indexes(owner) == [first.claim_id]

    await world.add_document(owner)  # waiting: it cannot be searched yet
    await add_ready(world, stranger, "Their text")  # of somebody else
    assert await retrieval.ready_indexes(owner) == [first.claim_id]

    second = await add_ready(world, owner, "Dogs walk.")
    assert set(await retrieval.ready_indexes(owner)) == {first.claim_id, second.claim_id}

    async with world.sessions() as session:  # it failed, and is waiting for a new attempt
        await session.execute(
            update(Document)
            .where(Document.id == first.id)
            .values(status=DocumentStatus.QUEUED, attempts=0)
        )
        await session.commit()
    assert await retrieval.ready_indexes(owner) == [second.claim_id]

    world.pdf = chunks("Cats sleep.")
    await world.run(first)  # indexed again, with the same text
    again = await world.read(first)
    assert again.status is DocumentStatus.READY
    assert again.claim_id not in (None, first.claim_id)  # a new index, so a new cache key
    assert set(await retrieval.ready_indexes(owner)) == {again.claim_id, second.claim_id}


async def test_search_can_be_held_to_the_indexes_that_a_cache_key_names(
    world: World, owner: UUID
) -> None:
    first = await add_ready(world, owner, QUESTION)
    assert first.claim_id is not None
    named = await service(world).ready_indexes(owner)
    second = await add_ready(world, owner, QUESTION + " And dogs?")  # ready a moment later

    held = await service(world).search(owner, QUESTION, indexes=named)
    free = await service(world).search(owner, QUESTION)

    assert {passage.document_id for passage in held} == {first.id}
    assert {passage.document_id for passage in free} == {first.id, second.id}
    # An index that is not valid any more finds nothing, and so does one of somebody else.
    stranger = await world.add_user("b@example.com")
    theirs = await add_ready(world, stranger, QUESTION)
    assert theirs.claim_id is not None
    assert await service(world).search(owner, QUESTION, indexes=[uuid4()]) == []
    assert await service(world).search(owner, QUESTION, indexes=[theirs.claim_id]) == []
    assert await service(world).search(owner, QUESTION, indexes=[]) == []


async def test_cached_answer_buys_no_embedding_and_a_new_document_ends_it(
    world: World, owner: UUID
) -> None:
    """Everything real but OpenAI: PostgreSQL, ChromaDB and Redis."""
    await add_ready(world, owner, "Dogs need walks.", QUESTION)
    openai = FakeOpenAI(
        StreamedAnswer("15 hours [1].").response(), StreamedAnswer("Still 15 [1].").response()
    )
    llm = LLMService(
        openai.provider(),
        LLMTracer(None, capture_content=False),
        CostGuard(world.sessions, world.limit),
    )
    redis = Redis.from_url(REDIS_URL.removesuffix("/0") + "/1")  # not the database of the app
    prefix = f"test-answer-{uuid4().hex}"
    cache = AnswerCache(redis, ttl_seconds=60, timeout=2, prefix=prefix)
    chat = ChatService(world.sessions, service(world), llm, cache=cache)
    try:
        first = [event async for event in chat.answer(owner, QUESTION, None)]
        bought = len(world.openai.requests)
        second = [event async for event in chat.answer(owner, QUESTION, None)]

        done = second[-1]
        assert isinstance(done, ChatDone) and isinstance(first[-1], ChatDone)
        assert (done.cached, done.cost_usd) == (True, Decimal(0))
        assert second[:-1] == [ChatText(text="15 hours [1].")]
        assert done.sources == first[-1].sources
        assert len(world.openai.requests) == bought  # no embedding of the question
        assert len(openai.requests) == 1  # and no answer of the model
        async with world.sessions() as session:
            usage = (await session.scalars(select(UsageLog).order_by(UsageLog.created_at))).all()
        assert [row.operation for row in usage] == [
            "embedding",
            "question_embedding",
            "chat",
            "chat_cached",
        ]

        await add_ready(world, owner, "Birds fly.")  # the documents are not the same any more
        third = [event async for event in chat.answer(owner, QUESTION, None)]

        fresh = third[-1]
        assert isinstance(fresh, ChatDone)
        assert (fresh.cached, len(openai.requests)) == (False, 2)
        assert fresh.cost_usd is not None and fresh.cost_usd > 0
    finally:
        keys = [key async for key in redis.scan_iter(match=f"{prefix}:*")]
        if keys:
            await redis.delete(*keys)
        await redis.aclose()


async def test_highest_cost_of_a_search_covers_what_the_search_really_reserves(
    world: World, owner: UUID
) -> None:
    await add_ready(world, owner, QUESTION)
    retrieval = service(world)
    highest = retrieval.highest_cost(QUESTION)

    await retrieval.search(owner, QUESTION)

    async with world.sessions() as session:
        paid = await session.scalar(
            select(UsageLog.cost_usd).where(UsageLog.operation == "question_embedding")
        )
    assert paid is not None
    assert 0 < paid <= highest
    # It counts bytes, and a text never has more tokens than bytes. "ä" is two bytes.
    assert retrieval.highest_cost("ä" * 10) == retrieval.highest_cost("a" * 20)
    assert retrieval.highest_cost("") == 0
