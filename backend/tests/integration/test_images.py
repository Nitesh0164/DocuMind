"""Processing images with the real PostgreSQL, ChromaDB and image program. OpenAI is a fake."""

import asyncio
from base64 import b64decode
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx2
import pytest
from sqlalchemy import select

from app.llm import prompts
from app.llm.prompts import DESCRIBE_IMAGE, Prompt
from app.llm.tracing import LLMTracer
from app.models import ContentType, Document, DocumentStatus, MediaText, UsageLog
from app.repositories.media_text import MediaTextRepository
from app.schemas.chat import ChatDone
from app.services.chat import ChatService
from app.services.cost_guard import CostGuard
from app.services.embeddings import EmbeddingService
from app.services.image_description import ImageDescriber
from app.services.ingestion import RetryLaterError
from app.services.llm import LLMService
from app.services.retrieval import RetrievalService
from app.storage.base import StorageError, thumbnail_key
from app.storage.local import LocalStorage
from tests.conftest import ReadLogs
from tests.files import make_image
from tests.integration.conftest import Sessions
from tests.integration.ingestion_world import World
from tests.llm_fakes import FakeEmbeddings, FakeOpenAI, StreamedAnswer, answer, error

pytestmark = pytest.mark.integration

REPLY = "Description: A cat on a sofa.\nText: PRIVATE SIGN"
PASSAGE = f"This passage describes an image. An AI model wrote it.\n{REPLY}"


def described(text: str = REPLY, finish_reason: str = "stop") -> httpx2.Response:
    message = {"role": "assistant", "content": text}
    return answer(choices=[{"index": 0, "finish_reason": finish_reason, "message": message}])


@pytest.fixture
def world(sessions: Sessions, tmp_path: Path, collection: Any) -> World:  # noqa: ANN401
    storage = LocalStorage(tmp_path / "uploads")
    return World(sessions, storage, tmp_path, FakeEmbeddings(), collection, pdf=[])


@pytest.fixture
async def owner(world: World) -> UUID:
    return await world.add_user("a@example.com")


@pytest.fixture
async def image(world: World, owner: UUID) -> Document:
    return await add_image(world, owner)


async def add_image(world: World, owner: UUID, width: int = 64) -> Document:
    return await world.add_document(owner, make_image(size=(width, 48)), ContentType.IMAGE)


async def saved_texts(world: World) -> list[MediaText]:
    async with world.sessions() as session:
        return list(await session.scalars(select(MediaText)))


async def run_and_expect_retry(world: World, document: Document) -> None:
    with pytest.raises(RetryLaterError):
        await world.run(document)


async def test_image_becomes_one_passage(
    world: World, owner: UUID, image: Document, read_logs: ReadLogs
) -> None:
    world.vision = FakeOpenAI(described())

    await world.run(image)

    document = await world.read(image)
    assert (document.status, document.error_message) == (DocumentStatus.READY, None)
    [row] = await world.rows(image)
    assert (row.type, row.page, row.position) == (ContentType.IMAGE, None, 0)
    [(text, metadata, _)] = (await world.vectors(image)).values()
    assert text == PASSAGE
    assert metadata["type"] == "image"
    assert "page" not in metadata

    # The model got our copy and the rules, and never the uploaded file.
    [request] = world.vision.requests
    system, user = request["messages"]
    assert system["content"] == prompts.get_prompt(DESCRIBE_IMAGE).render()
    [part] = user["content"]
    sent = b64decode(part["image_url"]["url"].removeprefix("data:image/jpeg;base64,"))
    assert sent.startswith(b"\xff\xd8\xff")
    assert await world.storage.exists(thumbnail_key(document.storage_key))

    [saved] = await saved_texts(world)
    assert (saved.document_id, saved.content) == (image.id, PASSAGE)
    assert (saved.model, saved.prompt) == ("gpt-6-luna", "describe_image@1")
    async with world.sessions() as session:
        usage = (await session.scalars(select(UsageLog).order_by(UsageLog.created_at))).all()
    assert [row.operation for row in usage] == ["image_description", "embedding"]
    assert {row.user_id for row in usage} == {owner}
    assert usage[0].cost_usd == Decimal("0.00017")  # what the answer says, not the estimate
    assert not usage[0].is_estimate
    for private in ("cat", "PRIVATE", "photo.png"):
        assert private not in str(read_logs())


async def test_image_is_cited_without_a_page(world: World, owner: UUID, image: Document) -> None:
    world.vision = FakeOpenAI(described())
    await world.run(image)
    guard, tracer = CostGuard(world.sessions, world.limit), LLMTracer(None, capture_content=False)
    embeddings = EmbeddingService(world.openai.embeddings(), tracer, guard)
    openai = FakeOpenAI(StreamedAnswer("A cat [1].").response())
    chat = ChatService(
        world.sessions,
        RetrievalService(world.sessions, embeddings, world.store()),
        LLMService(openai.provider(), tracer, guard),
    )

    done = [event async for event in chat.answer(owner, "What is on the sofa?", None)][-1]

    assert isinstance(done, ChatDone)
    [source] = done.sources
    assert (source.document_id, source.type, source.page) == (image.id, ContentType.IMAGE, None)
    assert PASSAGE.splitlines()[0] in str(openai.requests[0]["messages"])


# --- Nothing is bought twice ---


async def test_description_survives_a_failure_after_it(world: World, image: Document) -> None:
    world.vision = FakeOpenAI(described())  # a second request would find no reply
    world.openai.problems = [error(500)] * 3
    await run_and_expect_retry(world, image)
    assert (await world.read(image)).status is DocumentStatus.QUEUED

    await world.run(image)

    assert (await world.read(image)).status is DocumentStatus.READY
    assert len(world.vision.requests) == 1
    assert len(await saved_texts(world)) == 1


async def test_stopping_the_worker_does_not_lose_an_answer_that_has_arrived(
    world: World, image: Document, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.vision = FakeOpenAI(described())
    saving, go_on, saved = asyncio.Event(), asyncio.Event(), asyncio.Event()
    save = ImageDescriber._save

    async def slow_save(*args: Any, **values: Any) -> None:  # noqa: ANN401
        saving.set()
        await go_on.wait()
        await save(*args, **values)
        saved.set()

    monkeypatch.setattr(ImageDescriber, "_save", slow_save)
    task = asyncio.create_task(world.run(image))
    await saving.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    go_on.set()
    async with asyncio.timeout(10):
        await saved.wait()

    await world.run(image)

    assert (await world.read(image)).status is DocumentStatus.READY
    assert len(world.vision.requests) == 1


async def test_lost_answer_stays_reserved_and_is_bought_again(
    world: World, owner: UUID, image: Document
) -> None:
    """The known gap: OpenAI may have charged a call whose answer never reached us."""
    world.vision = FakeOpenAI(described(), described())
    world.vision.may_answer.clear()
    task = asyncio.create_task(world.run(image))
    await world.vision.arrived.acquire()
    reserved = await world.spent(owner)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert await world.spent(owner) == reserved > 0  # rather too much than too little

    world.vision.may_answer.set()
    await world.run(image)

    assert (await world.read(image)).status is DocumentStatus.READY
    assert len(world.vision.requests) == 2
    assert await world.spent(owner) > reserved


async def test_new_prompt_version_is_a_new_question(
    world: World, image: Document, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.vision = FakeOpenAI(described(), described("Description: Better."))
    world.openai.problems = [error(500)] * 3
    await run_and_expect_retry(world, image)
    monkeypatch.setitem(prompts._PROMPTS, DESCRIBE_IMAGE, Prompt(DESCRIBE_IMAGE, "2", "Better"))

    await world.run(image)

    assert {text.prompt for text in await saved_texts(world)} == {
        "describe_image@1",
        "describe_image@2",
    }
    [(text, _, _)] = (await world.vectors(image)).values()
    assert text.endswith("Better.")


async def test_saved_description_belongs_to_its_owner(
    world: World, owner: UUID, image: Document
) -> None:
    world.vision = FakeOpenAI(described())
    await world.run(image)
    [saved] = await saved_texts(world)
    stranger = await world.add_user("b@example.com")
    key = {"input_hash": saved.input_hash, "model": saved.model, "prompt": saved.prompt}

    async with world.sessions() as session:
        repository = MediaTextRepository(session)
        assert await repository.find(owner, image.id, **key) == PASSAGE
        assert await repository.find(stranger, image.id, **key) is None


# --- Images that cannot be used ---


async def test_damaged_image_costs_nothing(world: World, owner: UUID) -> None:
    document = await world.add_document(owner, make_image()[:-40], ContentType.IMAGE)

    await world.run(document)

    row = await world.read(document)
    assert row.status is DocumentStatus.FAILED
    assert "The image is damaged" in (row.error_message or "")
    assert world.vision.requests == []
    assert await world.spent(owner) == 0


async def test_refusal_is_not_taken_for_a_description(world: World, image: Document) -> None:
    world.vision = FakeOpenAI(described("I'm sorry, I can't help with that."))

    await world.run(image)

    row = await world.read(image)
    assert (row.status, row.error_message) == (
        DocumentStatus.FAILED,
        "The AI model did not describe this image.",
    )
    assert await saved_texts(world) == []
    assert await world.vectors(image) == {}


async def test_missing_text_is_not_hidden(world: World, image: Document) -> None:
    world.vision = FakeOpenAI(described("**Description:** A page\x00.\nText: A very", "length"))

    await world.run(image)

    [(text, _, _)] = (await world.vectors(image)).values()
    assert "**Description:** A page.\n" in text
    assert text.endswith("[The image contains more text, which is missing here.]")


async def test_full_storage_costs_nothing(
    world: World, owner: UUID, image: Document, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fail(*args: object) -> None:
        raise StorageError

    monkeypatch.setattr(world.storage, "save", fail)

    await run_and_expect_retry(world, image)

    assert world.vision.requests == []
    assert await world.spent(owner) == 0


# --- The budget ---


async def test_image_that_cannot_fit_into_the_budget_is_free(
    world: World, owner: UUID, image: Document
) -> None:
    world.limit = Decimal("0.0001")

    await world.run(image)

    assert "too large for your daily limit" in ((await world.read(image)).error_message or "")
    assert world.vision.requests == []
    assert await world.spent(owner) == 0


async def test_images_at_the_same_moment_share_one_budget(world: World, owner: UUID) -> None:
    """The limit covers two and a half reservations, so only two images may start."""
    world.vision = FakeOpenAI(described(), described())
    world.vision.may_answer.clear()
    first, *others = [await add_image(world, owner, width) for width in (64, 63, 62)]
    tasks = [asyncio.create_task(world.run(first))]
    await world.vision.arrived.acquire()
    reserved = await world.spent(owner)
    world.limit = reserved * Decimal("2.5")

    competing = [asyncio.create_task(world.run(document)) for document in others]
    await world.vision.arrived.acquire()
    # The other one ends by itself, because there is no money left for it.
    [loser], [winner] = await asyncio.wait(competing, return_when=asyncio.FIRST_COMPLETED)

    assert isinstance(loser.exception(), RetryLaterError)
    assert len(world.vision.requests) == 2
    assert await world.spent(owner) == reserved * 2 <= world.limit

    world.vision.may_answer.set()
    await asyncio.gather(*tasks, winner)
    assert await world.spent(owner) < reserved
