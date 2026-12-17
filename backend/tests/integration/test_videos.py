"""Processing videos with the real PostgreSQL and ChromaDB. OpenAI is a fake."""

from collections.abc import Awaitable, Callable
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import select

from app.ingestion.video import Picture, UnreadableVideoError, VideoPart
from app.llm.prompts import DESCRIBE_VIDEO, get_prompt
from app.llm.tracing import LLMTracer
from app.models import ContentType, Document, DocumentStatus, MediaText, UsageLog
from app.schemas.chat import ChatDone
from app.services import video_description
from app.services.chat import ChatService
from app.services.cost_guard import CostGuard
from app.services.embeddings import EmbeddingService
from app.services.ingestion import RetryLaterError
from app.services.llm import LLMService
from app.services.retrieval import RetrievalService
from app.storage.local import LocalStorage
from tests.conftest import ReadLogs
from tests.integration.conftest import Sessions
from tests.integration.ingestion_world import World
from tests.integration.test_images import described
from tests.integration.videos import make_video
from tests.llm_fakes import (
    FakeEmbeddings,
    FakeOpenAI,
    FakeSpeech,
    StreamedAnswer,
    error,
    spoken,
)

pytestmark = pytest.mark.integration

MOVING = ["-f", "lavfi", "-i", "testsrc2=s=640x360:r=5"]
TONE = ["-f", "lavfi", "-i", "sine"]


def passage(times: str, speech: str, description: str) -> str:
    return (
        f"This passage is from a video, {times}. AI models wrote down what can be heard and "
        f"seen.\nSpeech: {speech}\nDescription: {description}"
    )


@pytest.fixture
def world(sessions: Sessions, tmp_path: Path, collection: Any) -> World:  # noqa: ANN401
    storage = LocalStorage(tmp_path / "uploads")
    return World(sessions, storage, tmp_path, FakeEmbeddings(), collection, pdf=[])


@pytest.fixture
async def owner(world: World) -> UUID:
    return await world.add_user("a@example.com")


@pytest.fixture
async def video(world: World, owner: UUID) -> Document:
    return await world.add_document(owner, b"film", ContentType.VIDEO)


def make_part(number: int, *, sound: bool = True, pictures: int = 1) -> VideoPart:
    return VideoPart.model_construct(
        start=number * 30.0,
        end=number * 30 + 30.0,
        sound=b"RIFF sound %d" % number if sound else None,
        pictures=tuple(
            Picture.model_construct(
                second=number * 30 + i * 5, jpeg=b"%d %d" % (number, i), width=768, height=432
            )
            for i in range(pictures)
        ),
    )


@pytest.fixture
def parts(monkeypatch: pytest.MonkeyPatch) -> list[VideoPart]:
    """What ffmpeg found. Two parts, so four paid texts. Tests can change the list."""
    result = [make_part(0), make_part(1)]

    async def split(*args: object) -> list[VideoPart]:
        return result

    monkeypatch.setattr(video_description, "split_video", split)
    return result


async def saved_texts(world: World) -> list[str]:
    async with world.sessions() as session:
        return list(await session.scalars(select(MediaText.content).order_by(MediaText.created_at)))


def answer_all(world: World) -> None:
    world.speech = FakeSpeech(spoken("Hello."), spoken("Goodbye."))
    world.vision = FakeOpenAI(described("Description: A door."), described("Description: A cat."))


PASSAGES = [
    passage("0:00 to 0:30", "Hello.", "A door."),
    passage("0:30 to 1:00", "Goodbye.", "A cat."),
]


async def assert_ready(world: World, video: Document, passages: list[str]) -> None:
    row = await world.read(video)
    assert (row.status, row.error_message) == (DocumentStatus.READY, None)
    vectors = await world.vectors(video)
    texts = sorted((metadata["position"], text) for text, metadata, _ in vectors.values())
    assert [text for _, text in texts] == passages


# --- The whole way ---


async def test_real_video_becomes_passages_with_times(
    world: World, owner: UUID, tmp_path: Path, read_logs: ReadLogs
) -> None:
    film = make_video(tmp_path / "v.mp4", 40, inputs=[*MOVING, *TONE]).read_bytes()
    video = await world.add_document(owner, film, ContentType.VIDEO)
    world.speech = FakeSpeech(spoken("PRIVATE  words", 20.5), spoken("", 19.5))
    world.vision = FakeOpenAI(
        described("Description: A test.\nText: none"), described("**Description:** More.")
    )

    await world.run(video)

    first, second = await world.rows(video)
    assert (first.type, first.page, first.start_seconds) == (ContentType.VIDEO, None, 0)
    assert first.end_seconds == second.start_seconds == pytest.approx(20, abs=2)
    assert second.end_seconds == pytest.approx(40, abs=0.2)
    vectors = await world.vectors(video)
    text, metadata, _ = vectors[str(first.id)]
    assert "Speech: PRIVATE words\nDescription: A test.\nText: none" in text
    assert (metadata["type"], metadata["start_seconds"]) == ("video", 0)
    assert metadata["end_seconds"] == first.end_seconds
    assert "page" not in metadata
    assert "Speech: none\n**Description:** More." in vectors[str(second.id)][0]

    # The models got our cuts and pictures, and never the uploaded file or its name.
    assert all(sound.startswith(b"RIFF") for sound in world.speech.sounds)
    system, user = world.vision.requests[0]["messages"]
    assert system["content"] == get_prompt(DESCRIBE_VIDEO).render()
    times, *pictures = user["content"]
    assert times["text"].startswith("Times of the pictures: 0:00, 0:05, 0:10")
    assert len(pictures) == len(times["text"].split(","))
    assert "film.mp4" not in str(world.vision.requests)

    async with world.sessions() as session:
        usage = (await session.scalars(select(UsageLog).order_by(UsageLog.created_at))).all()
    assert [row.operation for row in usage] == [
        *["transcription"] * 2,
        *["video_description"] * 2,
        "embedding",
    ]
    assert {row.user_id for row in usage} == {owner}
    assert not any(row.is_estimate for row in usage)
    # 40 seconds at $0.0045 per minute
    assert sum(row.audio_seconds or 0 for row in usage) == 40
    assert sum(row.cost_usd for row in usage[:2]) == Decimal("0.003")
    assert [row.audio_seconds for row in usage[2:]] == [None] * 3
    assert "PRIVATE" not in str(read_logs())


async def test_video_is_cited_with_its_time(
    world: World, owner: UUID, video: Document, parts: list[VideoPart]
) -> None:
    answer_all(world)
    await world.run(video)
    guard, tracer = CostGuard(world.sessions, world.limit), LLMTracer(None, capture_content=False)
    embeddings = EmbeddingService(world.openai.embeddings(), tracer, guard)
    openai = FakeOpenAI(StreamedAnswer("One [1]. Two [2].").response())
    retrieval = RetrievalService(world.sessions, embeddings, world.store())
    chat = ChatService(world.sessions, retrieval, LLMService(openai.provider(), tracer, guard))

    done = [event async for event in chat.answer(owner, "What happens?", None)][-1]

    assert isinstance(done, ChatDone)
    assert {(s.document_id, s.type, s.page) for s in done.sources} == {
        (video.id, ContentType.VIDEO, None)
    }
    assert {(s.start_seconds, s.end_seconds) for s in done.sources} == {(0, 30), (30, 60)}
    stranger = await world.add_user("b@example.com")
    assert await retrieval.search(stranger, "What happens?") == []


# --- Nothing is bought twice ---


@pytest.mark.parametrize("bought", [0, 1, 2, 3, 4])
async def test_next_attempt_buys_only_what_is_missing(
    world: World, video: Document, parts: list[VideoPart], bought: int
) -> None:
    """The first attempt loses OpenAI after so many of the four texts."""
    failure = [error(500)] * 3  # all attempts of one call
    speech: list[Any] = [spoken("Hello."), spoken("Goodbye.")]
    views: list[Any] = [described("Description: A door."), described("Description: A cat.")]
    if bought < 2:
        speech[bought:bought] = failure
    elif bought < 4:
        views[bought - 2 : bought - 2] = failure
    else:
        world.openai.problems = list(failure)
    world.speech, world.vision = FakeSpeech(*speech), FakeOpenAI(*views)
    with pytest.raises(RetryLaterError):
        await world.run(video)
    assert len(await saved_texts(world)) == bought

    await world.run(video)

    await assert_ready(world, video, PASSAGES)
    assert len(await saved_texts(world)) == 4
    attempts = len(world.speech.sounds) + len(world.vision.requests)
    assert attempts == 4 + (3 if bought < 4 else 0)  # each text once, and the failures


async def test_silence_and_empty_answers_are_remembered(
    world: World, video: Document, parts: list[VideoPart]
) -> None:
    parts[:] = [make_part(0), make_part(1, sound=False)]
    world.speech = FakeSpeech(spoken("  "))  # music, for example
    world.vision = FakeOpenAI(described("Description: A door."), described("I can't help."))
    world.openai.problems = [error(500)] * 3
    with pytest.raises(RetryLaterError):
        await world.run(video)

    await world.run(video)

    await assert_ready(
        world,
        video,
        [passage("0:00 to 0:30", "none", "A door."), passage("0:30 to 1:00", "none", "none")],
    )
    assert len(world.speech.sounds) == 1
    assert len(world.vision.requests) == 2  # the refusal is neither repeated nor cited


async def test_replaced_worker_buys_nothing_more(
    world: World, video: Document, parts: list[VideoPart]
) -> None:
    """Its claim has expired, and another worker has taken the document."""
    answer_all(world)
    worker = world.worker()
    texts = worker._videos._texts  # type: ignore[union-attr]
    save: Callable[..., Awaitable[None]] = texts.save

    async def save_and_lose_claim(*args: Any) -> None:  # noqa: ANN401
        await save(*args)
        await world.expire_claim(video)

    texts.save = save_and_lose_claim  # type: ignore[method-assign]
    await worker.ingest(video.owner_id, video.id)

    assert len(world.speech.sounds) == 1
    assert world.vision.requests == []
    await world.run(video)
    await assert_ready(world, video, PASSAGES)
    assert len(world.speech.sounds) == 2


# --- Videos that cannot be used ---


async def test_video_without_any_content_fails(
    world: World, video: Document, parts: list[VideoPart]
) -> None:
    parts[:] = [make_part(0, sound=False, pictures=0)]

    await world.run(video)

    row = await world.read(video)
    assert row.status is DocumentStatus.FAILED
    assert "no speech and shows nothing" in (row.error_message or "")


async def test_unreadable_video_costs_nothing(
    world: World, owner: UUID, video: Document, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def split(*args: object) -> None:
        raise UnreadableVideoError("Too strange")

    monkeypatch.setattr(video_description, "split_video", split)

    await world.run(video)

    row = await world.read(video)
    assert (row.status, row.error_message) == (DocumentStatus.FAILED, "Too strange")
    assert await world.spent(owner) == 0


async def test_endless_speech_is_cut(world: World, video: Document, parts: list[VideoPart]) -> None:
    parts[:] = [make_part(0, pictures=0)]
    world.speech = FakeSpeech(spoken("la " * 5000))

    await world.run(video)

    [text] = await saved_texts(world)
    assert len(text) < 2100


# --- The budget ---


async def test_video_is_not_started_if_the_budget_covers_only_a_part(
    world: World, owner: UUID, video: Document, parts: list[VideoPart]
) -> None:
    parts[:] = [make_part(number, pictures=6) for number in range(6)]
    world.limit = Decimal("0.015")  # enough for the speech alone

    await world.run(video)

    assert "too large for your daily limit" in ((await world.read(video)).error_message or "")
    assert world.speech.sounds == []
    assert await world.spent(owner) == 0


async def test_three_minutes_stay_below_the_daily_limit(
    world: World, owner: UUID, video: Document, parts: list[VideoPart]
) -> None:
    parts[:] = [make_part(number, pictures=6) for number in range(6)]
    world.limit = Decimal("0.025")
    reserved: list[Decimal] = []

    world.speech = FakeSpeech(*[spoken(f"Word {n}.", 30) for n in range(6)])
    world.vision = FakeOpenAI(*[described(f"Description: {n}.") for n in range(6)])
    settle = CostGuard.settle

    async def watch(guard: CostGuard, *args: Any, **values: Any) -> None:  # noqa: ANN401
        reserved.append(await world.spent(owner))  # with the reservation of this call
        await settle(guard, *args, **values)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(CostGuard, "settle", watch)
        await world.run(video)

    assert (await world.read(video)).status is DocumentStatus.READY
    assert len(reserved) == 13  # 6 for speech, 6 for pictures and 1 for the search
    assert max(reserved) <= world.limit
