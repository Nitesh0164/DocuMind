"""Tests for the cost of a call."""

from decimal import Decimal
from typing import get_args

import pytest

from app.core.config import OpenAIModel
from app.llm.base import ChatMessage, ImageInput, Price, TokenUsage, ToolCall, ToolSpec
from app.llm.openai_provider import _REASONING
from app.llm.pricing import (
    EXPECTED_IMAGE_TOKENS,
    HIGHEST_IMAGE_TOKENS,
    PRICES,
    TRANSCRIPTION_PRICES,
    CallCost,
    Charge,
    calculate_budget,
    calculate_cost,
    charge_for,
    charge_for_audio,
    expected_usage,
    highest_usage,
)
from app.llm.prompts import DESCRIBE_IMAGE, get_prompt

MILLION = 1_000_000


def test_every_allowed_model_has_a_price_and_a_reasoning_setting() -> None:
    assert set(get_args(OpenAIModel)) == PRICES.keys() == _REASONING.keys()
    assert PRICES.keys() == HIGHEST_IMAGE_TOKENS.keys() == EXPECTED_IMAGE_TOKENS.keys()


@pytest.mark.parametrize(
    ("model", "usage", "expected"),
    [
        ("gpt-6-luna", TokenUsage(200_000, 0), "0.02"),
        ("gpt-6-luna", TokenUsage(200_000, 0, cached_tokens=200_000), "0.002"),
        ("gpt-6-luna", TokenUsage(200_000, 0, cache_write_tokens=200_000), "0.025"),
        ("gpt-6-luna", TokenUsage(0, MILLION), "0.50"),
        # 600 * 0.10 + 1000 * 0.01 + 400 * 0.125 + 100 * 0.50 = 170, divided by a million
        ("gpt-6-luna", TokenUsage(2000, 100, 1000, 400), "0.00017"),
        ("gpt-4o-mini", TokenUsage(2000, 100, 1000), "0.000285"),
        # Above 272,000 input tokens: input costs double, output one and a half times.
        ("gpt-6-luna", TokenUsage(272_000, 1000), "0.0277"),
        ("gpt-6-luna", TokenUsage(272_001, 1000), "0.0551502"),
        ("gpt-6-luna", TokenUsage(0, 0), "0"),
    ],
)
def test_cost_is_exact(model: OpenAIModel, usage: TokenUsage, expected: str) -> None:
    assert calculate_cost(PRICES[model], usage) == Decimal(expected)


def test_cost_fits_the_database_column() -> None:
    cost = calculate_cost(PRICES["gpt-6-luna"], TokenUsage(3, 0, cache_write_tokens=3))

    assert cost == Decimal("0.00000038")  # 0.000000375, rounded to 8 places


@pytest.mark.parametrize("text", ["Hello", "नमस्ते दुनिया", "👩‍👩‍👧‍👦", "\ud800"])
def test_highest_usage_counts_bytes_and_the_whole_output_limit(text: str) -> None:
    usage = highest_usage([ChatMessage("system", "Be brief."), ChatMessage("user", text)], 500)

    size = len("Be brief.") + len(text.encode("utf-8", "surrogatepass"))
    assert usage == TokenUsage(size + 40, 500, cache_write_tokens=size + 40)


def test_highest_usage_also_counts_the_tools_and_the_calls_that_the_model_made() -> None:
    tool = ToolSpec("search", "Find text.", {"type": "object"})
    call = ToolCall("call_1", "search", '{"query": "ü"}')  # ü is two bytes
    messages = [
        ChatMessage("user", "Hi"),
        ChatMessage("assistant", "", tool_calls=(call,)),
        ChatMessage("tool", "[]", tool_call_id="call_1"),
    ]

    usage = highest_usage(messages, 100, tools=[tool])

    question = 2
    asked = len("call_1") + len("search") + 15  # in the message of the assistant
    result = len("[]") + len("call_1")
    described = len("search") + len("Find text.") + len('{"type": "object"}')
    extra = 3 * 20 + 2 * 30  # three messages, and one tool and one call
    assert usage.input_tokens == question + asked + result + described + extra == 191
    assert usage == TokenUsage(191, 100, cache_write_tokens=191)


def test_tools_never_make_a_call_look_cheaper() -> None:
    tool = ToolSpec("search", "Find text.", {"type": "object", "properties": {}})
    messages = [ChatMessage("user", "Hi " * 100)]
    count = EXPECTED_IMAGE_TOKENS["gpt-6-luna"]

    assert (
        highest_usage(messages, 100, tools=[tool]).input_tokens
        > highest_usage(messages, 100).input_tokens
    )
    assert (
        expected_usage(messages, 100, count, tools=[tool]).input_tokens
        > expected_usage(messages, 100, count).input_tokens
    )
    # And the highest count stays above the expected one.
    assert (
        highest_usage(messages, 100, tools=[tool]).input_tokens
        > expected_usage(messages, 100, count, tools=[tool]).input_tokens
    )


@pytest.mark.parametrize("price", PRICES.values())
def test_no_kind_of_input_costs_more_than_the_estimate(price: Price) -> None:
    assert price.cache_write >= max(price.input, price.cached_input)


@pytest.mark.parametrize("price", PRICES.values())
@pytest.mark.parametrize("size", [1, 1000, 271_990, 272_000, 400_000])  # also very long ones
def test_no_attempt_can_cost_more_than_the_highest_charge(price: Price, size: int) -> None:
    highest_tokens = highest_usage([ChatMessage("user", "x" * size)], 1000)
    highest = charge_for(price, highest_tokens).cost

    for tokens in (1, size // 4, size, highest_tokens.input_tokens):
        for cached, written in [(0, 0), (tokens, 0), (0, tokens), (tokens // 2, tokens // 2)]:
            for output in (0, 1, 1000):
                usage = TokenUsage(tokens, output, cached, written)
                assert calculate_cost(price, usage) <= highest


@pytest.mark.parametrize(
    ("model", "width", "height", "expected"),
    [
        ("gpt-6-luna", 1, 1, 3),  # one square, always rounded up
        ("gpt-6-luna", 33, 32, 5),
        ("gpt-6-luna", 1536, 1536, 5760),  # our largest image: 48 * 48 squares
        ("gpt-4o-mini", 512, 512, 2833 + 5667),
        ("gpt-4o-mini", 513, 100, 2833 + 2 * 5667),
        ("gpt-4o-mini", 1536, 1536, 2833 + 4 * 5667),  # counted as 768 x 768
        ("gpt-4o-mini", 1536, 1, 2833 + 3 * 5667),
    ],
)
def test_highest_number_of_tokens_of_an_image(
    model: OpenAIModel, width: int, height: int, expected: int
) -> None:
    assert HIGHEST_IMAGE_TOKENS[model](ImageInput(b"", width, height)) == expected


def test_reserved_image_covers_every_factor_that_openai_publishes() -> None:
    reserved = HIGHEST_IMAGE_TOKENS["gpt-6-luna"](ImageInput(b"", 1536, 1152))

    for factor in (Decimal("1.2"), Decimal("1.5"), Decimal("1.62"), Decimal("2.46")):
        assert 48 * 36 * factor <= reserved


def test_image_counts_by_its_size_and_never_looks_free() -> None:
    small, large = (
        [ChatMessage("user", "x", (ImageInput(jpeg, 64, 64),))] for jpeg in (b"1", b"1" * 9999)
    )
    count = HIGHEST_IMAGE_TOKENS["gpt-6-luna"]

    assert highest_usage(small, 10, count) == highest_usage(large, 10, count)
    assert highest_usage(small, 10, count).input_tokens == 1 + 20 + 10
    with pytest.raises(ValueError, match="look free"):
        highest_usage(small, 10)


def test_charges_can_be_multiplied_and_added() -> None:
    one = Charge(10, 5, Decimal("0.1"))

    assert one.times(0) == Charge(0, 0, Decimal(0))
    assert one.times(2).plus(one) == Charge(30, 15, Decimal("0.3"))


# --- Planning several calls ---


def video_calls(sound_seconds: int, width: int, height: int) -> list[CallCost]:
    """A video with 30 seconds per part, each with sound and seven different pictures."""
    luna = PRICES["gpt-6-luna"]
    images = (ImageInput(b"", width, height),) * 7
    messages = [ChatMessage("system", "x" * 1600), ChatMessage("user", "x" * 60, images)]
    expected = expected_usage(messages, 800, EXPECTED_IMAGE_TOKENS["gpt-6-luna"])
    highest = highest_usage(messages, 800, HIGHEST_IMAGE_TOKENS["gpt-6-luna"])
    price = TRANSCRIPTION_PRICES["gpt-transcribe"]
    speech = CallCost(
        charge_for_audio(price, Decimal(30)).cost, charge_for_audio(price, Decimal(31)).cost * 3
    )
    view = CallCost(charge_for(luna, expected).cost, charge_for(luna, highest).cost * 3)
    parts = sound_seconds // 30
    return [speech] * parts + [view] * parts


def test_budget_needs_room_for_each_reservation_at_its_moment() -> None:
    calls = [CallCost(Decimal(1), Decimal(5)), CallCost(Decimal(2), Decimal(3))]

    assert calculate_budget([]) == 0
    assert calculate_budget(calls) == 5  # the second one needs only 1 + 3
    assert calculate_budget(reversed(calls)) == 2 + 5
    assert calculate_budget([CallCost(Decimal(4), Decimal(1))]) == 4


@pytest.mark.parametrize(("width", "height"), [(768, 432), (432, 768), (768, 576), (768, 768)])
def test_three_minutes_of_video_fit_into_the_budget_of_a_day(width: int, height: int) -> None:
    assert calculate_budget(video_calls(180, width, height)) <= Decimal("0.025")


def test_expected_cost_is_close_to_what_we_have_measured() -> None:
    """The first real image: 1536 x 1024 pixels, 2105 input tokens, see NOTES.md."""
    prompt = get_prompt(DESCRIBE_IMAGE).render()
    messages = [
        ChatMessage("system", prompt),
        ChatMessage("user", "", (ImageInput(b"", 1536, 1024),)),
    ]

    expected = expected_usage(messages, 1000, EXPECTED_IMAGE_TOKENS["gpt-6-luna"])
    highest = highest_usage(messages, 1000, HIGHEST_IMAGE_TOKENS["gpt-6-luna"])

    assert 2105 <= expected.input_tokens <= 2105 * Decimal("1.15")
    assert highest.input_tokens > 2 * 2105  # the reservation did not become smaller


def test_sound_costs_by_time() -> None:
    minute = charge_for_audio(TRANSCRIPTION_PRICES["gpt-transcribe"], Decimal(60))

    assert minute == Charge(0, 0, Decimal("0.00450000"), Decimal(60))
    assert minute.times(2).plus(minute).audio_seconds == 180
