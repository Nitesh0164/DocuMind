"""Tests for describing an image: paid once, and never a refusal as if it was a fact.

OpenAI, the cost guard and the store of bought texts are fakes. The real database is used in
integration/test_images.py.
"""

import hashlib
from uuid import uuid4

import pytest

from app.ingestion.image import CleanImage, UnreadableImageError
from app.llm.base import LLMError, LLMResult, TokenUsage
from app.services.cost_guard import TooExpensiveError
from app.services.image_description import ImageDescriber, read_description, remove_unusable
from app.services.llm import LLMService
from app.services.media_texts import TextKey
from tests.conftest import ReadLogs
from tests.llm_fakes import FakeOpenAI, Reply, error
from tests.media_fakes import BudgetGuard, FakeTexts, b64, described
from tests.test_llm_service import NO_TRACING

OWNER, DOCUMENT = uuid4(), uuid4()
JPEG = b"\xff\xd8 private picture"
IMAGE = CleanImage(image=b64(JPEG), width=640, height=480, thumbnail=b64(b"small"))
REPLY = "Description: A cat on a sofa.\nText: PRIVATE SIGN"
LABEL = "This passage describes an image. An AI model wrote it."
KEY = TextKey(hashlib.sha256(JPEG).hexdigest(), "gpt-6-luna", "describe_image@1")


class World:
    def __init__(self, *replies: Reply) -> None:
        self.openai = FakeOpenAI(*replies)
        self.guard = BudgetGuard()
        self.texts = FakeTexts(self.guard.steps)
        self.describer = ImageDescriber(
            self.texts, LLMService(self.openai.provider(), NO_TRACING, self.guard)
        )

    async def describe(self, image: CleanImage = IMAGE) -> str:
        return await self.describer.describe(OWNER, DOCUMENT, image)


def result(text: str, finish_reason: str = "stop") -> LLMResult:
    return LLMResult(
        text=text, usage=TokenUsage(input_tokens=1, output_tokens=1), finish_reason=finish_reason
    )


# --- Reading what the model wrote ---


@pytest.mark.parametrize(
    "text",
    [
        "Description: A cat.",
        "description: a cat",
        "**Description:** A cat.",  # models like to add these
        "## Description\nA cat.",
        "\n  Description: A cat.",
    ],
)
def test_answer_in_the_expected_form_is_a_description(text: str) -> None:
    assert read_description(result(text)) == text.strip()


@pytest.mark.parametrize(
    "text",
    [
        "",
        "I can't help with that.",
        "I'm sorry, but I cannot describe this image.",
        "The description: a cat",  # not at the start
        "Descriptions are not possible.",  # another word
    ],
)
def test_refusal_is_not_a_description(text: str, read_logs: ReadLogs) -> None:
    """It would be found by the search and cited as if it said something about the image."""
    assert read_description(result(text)) is None

    (line,) = read_logs()
    assert (line["event"], line["finish_reason"]) == ("nothing_described", "stop")
    assert text == "" or text not in str(line)  # what the model wrote stays out of the log


def test_description_that_was_cut_off_says_so() -> None:
    text = read_description(result("Description: A long page with", "length"))

    assert text == "Description: A long page with\n[There is more text, which is missing here.]"


def test_characters_that_postgresql_cannot_store_are_removed() -> None:
    assert remove_unusable("  A\x00 cat\ud800 sat\udfff.  ") == "A cat sat."
    assert read_description(result("Description:\x00 A cat.")) == "Description: A cat."


# --- Buying a description ---


async def test_image_is_described_once_and_the_text_is_saved_at_once() -> None:
    world = World(described(REPLY))

    text = await world.describe()

    assert text == f"{LABEL}\n{REPLY}"
    assert world.texts.saved == {(DOCUMENT, KEY): text}
    # The budget is checked before anything is reserved, and the text is saved right after
    # the call is paid.
    assert world.guard.steps == ["check", "reserve", "settle", "save"]
    (request,) = world.openai.requests
    system, user = request["messages"]
    assert system["content"].startswith("You describe an image for a search engine.")
    (picture,) = [part for part in user["content"] if part["type"] == "image_url"]
    assert picture["image_url"]["url"].endswith(b64(JPEG).decode())


async def test_second_attempt_for_the_same_image_buys_nothing() -> None:
    world = World(described(REPLY))  # one reply only: a second request would fail
    first = await world.describe()
    world.guard.steps.clear()

    again = await world.describe()

    assert again == first
    assert world.guard.steps == []  # no check, no reservation, no payment
    assert len(world.openai.requests) == 1


async def test_another_picture_of_the_same_document_is_bought_on_its_own() -> None:
    world = World(described(REPLY), described("Description: A dog."))
    other = CleanImage(image=b64(b"another picture"), width=1, height=1, thumbnail=b64(b"s"))

    first = await world.describe()
    second = await world.describe(other)

    assert (first, second) == (f"{LABEL}\n{REPLY}", f"{LABEL}\nDescription: A dog.")
    assert len(world.texts.saved) == 2


async def test_text_of_another_owner_is_not_reused() -> None:
    world = World(described(REPLY), described("Description: Mine."))
    await world.describe()

    text = await world.describer.describe(uuid4(), DOCUMENT, IMAGE)  # not the owner

    assert text == f"{LABEL}\nDescription: Mine."
    assert len(world.openai.requests) == 2


async def test_refusal_fails_the_image_and_is_not_saved() -> None:
    world = World(described("I can't help with that."), described(REPLY))

    with pytest.raises(UnreadableImageError, match="did not describe this image"):
        await world.describe()

    assert world.texts.saved == {}
    assert world.guard.steps == ["check", "reserve", "settle"]  # it was paid, but nothing kept
    # Nothing was saved, so a later attempt asks again and can succeed.
    assert await world.describe() == f"{LABEL}\n{REPLY}"


async def test_cut_off_description_is_kept_with_a_note() -> None:
    world = World(described("**Description:** A page\x00.\nText: A very", "length"))

    text = await world.describe()

    assert text == (
        f"{LABEL}\n**Description:** A page.\nText: A very\n"
        "[There is more text, which is missing here.]"
    )
    assert world.texts.saved[(DOCUMENT, KEY)] == text


async def test_image_that_does_not_fit_into_the_budget_is_never_sent() -> None:
    world = World(described(REPLY))
    world.guard.too_expensive = True

    with pytest.raises(TooExpensiveError):
        await world.describe()

    assert world.openai.requests == []
    assert world.guard.steps == ["check"]
    assert world.texts.saved == {}
    # The check asks for what the call reserves: the highest cost of every attempt.
    assert world.guard.checked[0] > 0


async def test_budget_check_asks_for_exactly_what_the_call_reserves() -> None:
    world = World(described(REPLY))

    await world.describe()

    assert world.guard.reserved is not None
    assert world.guard.checked == [world.guard.reserved.cost]


async def test_failed_call_saves_nothing_and_the_next_attempt_pays_again() -> None:
    world = World(error(400), described(REPLY))

    with pytest.raises(LLMError):
        await world.describe()
    assert world.texts.saved == {}

    assert await world.describe() == f"{LABEL}\n{REPLY}"
    assert len(world.openai.requests) == 2
