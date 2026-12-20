"""Tests for turning a video into passages: every text is paid once, in a fixed order.

ffmpeg, OpenAI, the cost guard and the store of bought texts are fakes. The real ones are
used in integration/test_videos.py.
"""

from pathlib import Path
from uuid import uuid4

import pytest

from app.ingestion.limits import VideoLimits
from app.ingestion.video import Picture, UnreadableVideoError, VideoPart
from app.llm.base import LLMError
from app.llm.pricing import CallCost, calculate_budget
from app.services.cost_guard import TooExpensiveError
from app.services.llm import LLMService
from app.services.transcription import TranscriptionService
from app.services.video_description import VideoDescriber, VideoPassage, format_time
from tests.llm_fakes import FakeOpenAI, FakeSpeech, error, spoken
from tests.media_fakes import BudgetGuard, FakeTexts, b64, described
from tests.test_llm_service import NO_TRACING

OWNER, DOCUMENT = uuid4(), uuid4()
LIMITS = VideoLimits(max_seconds=120)
VIDEO = Path("film.mp4")  # never opened: the program that splits videos is a fake here


def picture(second: int, content: bytes = b"") -> Picture:
    return Picture(second=second, jpeg=b64(content or f"jpeg {second}".encode()), width=4, height=3)


def part(start: float, *, sound: bytes | None = b"", pictures: int = 2) -> VideoPart:
    """30 seconds of a video. `sound=None` is silence, `pictures=0` shows nothing new."""
    wav = None if sound is None else b64(b"RIFF" + (sound or f"sound {start}".encode()))
    return VideoPart(
        start=start,
        end=start + 30,
        sound=wav,
        pictures=tuple(picture(int(start) + 5 * number) for number in range(pictures)),
    )


class StopWorking(Exception):
    """The worker was told to give this job up."""


class World:
    def __init__(self, parts: list[VideoPart], monkeypatch: pytest.MonkeyPatch) -> None:
        self.parts = parts
        self.speech = FakeSpeech()
        self.vision = FakeOpenAI()
        self.guard = BudgetGuard()
        self.steps = self.guard.steps
        self.texts = FakeTexts(self.steps)
        self.split: list[tuple[Path, VideoLimits]] = []
        self.stop_before: int | None = None  # give up before this paid request (0 = the first)
        self._asked = 0
        llm = LLMService(self.vision.provider(), NO_TRACING, self.guard)
        self.transcription = TranscriptionService(
            self.speech.transcription(), NO_TRACING, self.guard
        )
        self.llm = llm
        self.describer = VideoDescriber(self.texts, llm, self.transcription, self.guard, LIMITS)

        async def split_video(path: Path, limits: VideoLimits) -> list[VideoPart]:
            self.split.append((path, limits))
            return self.parts

        monkeypatch.setattr("app.services.video_description.split_video", split_video)

    def will_say(self, *texts: str) -> None:
        self.speech._replies += [spoken(text) for text in texts]

    def will_show(self, *texts: str) -> None:
        self.vision._replies += [described(text) for text in texts]

    async def _before_buying(self) -> None:
        if self.stop_before == self._asked:
            raise StopWorking
        self._asked += 1
        self.steps.append("ask")

    async def describe(self) -> list[VideoPassage]:
        return await self.describer.describe(OWNER, DOCUMENT, VIDEO, self._before_buying)

    @property
    def paid_requests(self) -> int:
        return len(self.speech.requests) + len(self.vision.requests)


@pytest.fixture
def two_parts(monkeypatch: pytest.MonkeyPatch) -> World:
    return World([part(0), part(30)], monkeypatch)


def passage(start: str, end: str, speech: str, description: str) -> str:
    return (
        f"This passage is from a video, {start} to {end}. AI models wrote down what can be "
        f"heard and seen.\nSpeech: {speech}\nDescription: {description}"
    )


def test_times_are_written_as_minutes_and_seconds() -> None:
    assert [format_time(seconds) for seconds in (0, 9.9, 65, 600, 3599.5)] == [
        "0:00",
        "0:09",
        "1:05",
        "10:00",
        "59:59",
    ]


async def test_each_part_becomes_a_passage_with_its_times_speech_and_pictures(
    two_parts: World,
) -> None:
    world = two_parts
    world.will_say("PRIVATE words", "more   words\n here")
    world.will_show("Description: A door.", "**Description:** A cat.")

    passages = await world.describe()

    assert [(one.start, one.end) for one in passages] == [(0, 30), (30, 60)]
    assert passages[0].text == passage("0:00", "0:30", "PRIVATE words", "A door.")
    # What is said is put on one line. What is seen is kept as the model wrote it.
    assert passages[1].text == (
        "This passage is from a video, 0:30 to 1:00. AI models wrote down what can be heard "
        "and seen.\nSpeech: more words here\n**Description:** A cat."
    )
    assert world.split == [(VIDEO, LIMITS)]
    assert "PRIVATE" not in repr(passages)  # a passage does not print its text


async def test_all_speech_is_bought_before_the_pictures_and_each_text_is_saved_at_once(
    two_parts: World,
) -> None:
    world = two_parts
    world.will_say("one", "two")
    world.will_show("Description: A door.", "Description: A cat.")

    await world.describe()

    one_purchase = ["ask", "reserve", "settle", "save"]
    assert world.steps == ["check", *one_purchase * 4]
    # The sounds of both parts first, then their pictures.
    first, second = world.speech.sounds
    assert first.startswith(b"RIFFsound 0\r\n")
    assert second.startswith(b"RIFFsound 30\r\n")
    assert len(world.speech.requests) == 2
    times = [request["messages"][1]["content"][0]["text"] for request in world.vision.requests]
    assert times == ["Times of the pictures: 0:00, 0:05", "Times of the pictures: 0:30, 0:35"]
    assert sorted(world.texts.saved.values()) == [
        "Description: A cat.",
        "Description: A door.",
        "Speech: one",
        "Speech: two",
    ]


async def test_whole_video_must_fit_into_the_budget_before_anything_is_bought(
    two_parts: World,
) -> None:
    world = two_parts
    world.guard.too_expensive = True

    with pytest.raises(TooExpensiveError):
        await world.describe()

    # Better nothing than half of a video that nobody can search.
    assert world.steps == ["check"]
    assert world.paid_requests == 0
    assert world.texts.saved == {}


async def test_budget_check_asks_for_all_missing_texts_together(two_parts: World) -> None:
    world = two_parts
    world.will_say("one", "two")
    world.will_show("Description: A door.", "Description: A cat.")

    await world.describe()

    speech = world.transcription.estimate(30)
    (needed,) = world.guard.checked
    assert needed > speech.reserved  # more than one call alone
    assert needed > 0
    # And less than every reservation added up: most of each comes back before the next call.
    assert needed == calculate_budget([speech, speech, *[_view_cost(world)] * 2])


def _view_cost(world: World) -> CallCost:
    """What one request about two small pictures costs, as the describer plans it."""
    purchase = world.describer._plan_view(OWNER, world.parts[0])
    assert purchase is not None
    return purchase.cost


async def test_second_attempt_buys_nothing_and_checks_no_budget(two_parts: World) -> None:
    world = two_parts
    world.will_say("one", "two")
    world.will_show("Description: A door.", "Description: A cat.")
    first = await world.describe()
    world.steps.clear()

    again = await world.describe()

    assert again == first
    assert world.steps == []
    assert world.paid_requests == 4


async def test_attempt_after_a_crash_buys_only_what_is_missing(two_parts: World) -> None:
    world = two_parts
    world.will_say("one", "two")
    world.will_show("Description: A door.")  # then OpenAI fails
    world.vision._replies.append(error(400))
    with pytest.raises(LLMError):
        await world.describe()
    assert len(world.texts.saved) == 3  # what was paid is kept
    world.steps.clear()
    first_budget = world.guard.checked.pop()

    world.will_show("Description: A cat.")
    passages = await world.describe()

    assert world.steps == ["check", "ask", "reserve", "settle", "save"]
    assert world.guard.checked[0] < first_budget  # only the one missing text
    assert len(world.speech.requests) == 2  # no speech was bought twice
    assert passages[1].text == passage("0:30", "1:00", "two", "A cat.")


async def test_worker_can_stop_before_each_paid_request_and_keeps_what_it_has(
    two_parts: World,
) -> None:
    world = two_parts
    world.will_say("one", "two")
    world.stop_before = 1

    with pytest.raises(StopWorking):
        await world.describe()

    assert world.steps == ["check", "ask", "reserve", "settle", "save"]
    assert world.paid_requests == 1
    assert list(world.texts.saved.values()) == ["Speech: one"]


async def test_silent_part_and_part_without_new_pictures_cost_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = World([part(0, sound=None), part(30, pictures=0)], monkeypatch)
    world.will_say("only sound")
    world.will_show("Description: Only pictures.")

    passages = await world.describe()

    assert [one.text for one in passages] == [
        passage("0:00", "0:30", "none", "Only pictures."),
        "This passage is from a video, 0:30 to 1:00. AI models wrote down what can be heard "
        "and seen.\nSpeech: only sound\nDescription: none",
    ]
    assert world.paid_requests == 2  # and not four


async def test_empty_speech_is_saved_too_so_that_it_is_not_asked_again(
    two_parts: World,
) -> None:
    world = two_parts
    world.will_say("  \n ", "\x00")
    world.will_show("Description: A door.", "Description: A cat.")

    passages = await world.describe()

    assert passages[0].text == passage("0:00", "0:30", "none", "A door.")
    assert list(world.texts.saved.values()).count("Speech: none") == 2
    await world.describe()
    assert len(world.speech.requests) == 2


async def test_model_that_repeats_a_word_forever_is_cut(two_parts: World) -> None:
    world = two_parts
    world.will_say("la " * 5000, "two")
    world.will_show("Description: A door.", "Description: A cat.")

    passages = await world.describe()

    speech = passages[0].text.splitlines()[1]
    assert len(speech) == len("Speech: ") + 2000
    assert speech.startswith("Speech: la la la")


async def test_one_part_that_the_model_will_not_describe_does_not_fail_the_video(
    two_parts: World,
) -> None:
    world = two_parts
    world.will_say("one", "two")
    world.will_show("Description: A door.", "I can't help with that.")

    passages = await world.describe()

    assert passages[1].text == (
        "This passage is from a video, 0:30 to 1:00. AI models wrote down what can be heard "
        "and seen.\nSpeech: two\nDescription: none"
    )
    assert "I can't help" not in str([one.text for one in passages])


async def test_video_without_speech_and_without_anything_to_see_is_refused(
    two_parts: World,
) -> None:
    world = two_parts
    world.will_say("", " ")
    world.will_show("I can't help with that.", "Sorry.")

    with pytest.raises(UnreadableVideoError, match="no speech and shows nothing"):
        await world.describe()

    assert world.paid_requests == 4  # it was asked, and the answers are kept
    assert len(world.texts.saved) == 4


async def test_video_that_has_no_sound_and_no_pictures_is_refused_without_paying(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for parts in ([], [part(0, sound=None, pictures=0)]):
        world = World(parts, monkeypatch)

        with pytest.raises(UnreadableVideoError):
            await world.describe()

        assert world.steps == []
        assert world.paid_requests == 0


async def test_same_pictures_at_other_times_are_other_pictures(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The times are part of what the model is asked, so they are part of the key."""
    same = b"the same jpeg"
    first = VideoPart(start=0, end=30, sound=None, pictures=(picture(0, same),))
    second = VideoPart(start=30, end=60, sound=None, pictures=(picture(30, same),))
    world = World([first, second], monkeypatch)
    world.will_show("Description: At the start.", "Description: Later.")

    passages = await world.describe()

    assert len(world.vision.requests) == 2
    assert [one.text.splitlines()[-1] for one in passages] == [
        "Description: At the start.",
        "Description: Later.",
    ]
