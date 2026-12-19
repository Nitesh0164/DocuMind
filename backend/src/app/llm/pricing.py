"""What a call costs.

Checked on 2026-12-16: https://developers.openai.com/api/docs/pricing
Images, on 2026-12-17: https://developers.openai.com/api/docs/guides/images-vision

There are two kinds of numbers here. The highest possible cost is what we reserve, so that
nobody can spend more than their limit. The expected cost only answers the question if it
makes sense to start work that needs many calls.
"""

import json
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from decimal import Decimal
from math import ceil

from app.core.config import OpenAIEmbeddingModel, OpenAIModel, OpenAITranscriptionModel
from app.llm.base import ChatMessage, ImageInput, Price, TokenUsage, ToolSpec

_MILLION = 1_000_000
# usage_logs.cost_usd stores 8 decimal places.
_SMALLEST_STEP = Decimal("0.00000001")

# A very long prompt makes the whole call more expensive.
_LONG_PROMPT_TOKENS = 272_000
_LONG_INPUT_FACTOR = Decimal("2")
_LONG_OUTPUT_FACTOR = Decimal("1.5")

# Generous room for what OpenAI adds around each message, such as its role.
_EXTRA_TOKENS_PER_MESSAGE = 20
# The same for each tool that is described to the model, and for each call that the model
# has made. OpenAI does not publish how it writes them into the prompt.
_EXTRA_TOKENS_PER_TOOL = 30


PRICES: dict[OpenAIModel, Price] = {
    "gpt-6-luna": Price(
        input=Decimal("0.10"),
        cached_input=Decimal("0.01"),
        cache_write=Decimal("0.125"),
        output=Decimal("0.50"),
    ),
    "gpt-4o-mini": Price(
        input=Decimal("0.15"),
        cached_input=Decimal("0.075"),
        cache_write=Decimal("0.15"),  # no extra charge for this model
        output=Decimal("0.60"),
    ),
}


_EMBEDDING_INPUT = Decimal("0.02")
EMBEDDING_PRICES: dict[OpenAIEmbeddingModel, Price] = {
    # Only input is paid, and there is no cache.
    "text-embedding-3-small": Price(
        input=_EMBEDDING_INPUT,
        cached_input=_EMBEDDING_INPUT,
        cache_write=_EMBEDDING_INPUT,
        output=Decimal(0),
    ),
}


# Dollars per minute of sound. Silence costs the same.
TRANSCRIPTION_PRICES: dict[OpenAITranscriptionModel, Decimal] = {
    "gpt-transcribe": Decimal("0.0045"),
}


def _count_patches(factor: float) -> Callable[[ImageInput], int]:
    """For models that cover an image with squares of 32 x 32 pixels, and count those."""

    def count(image: ImageInput) -> int:
        return ceil(ceil(image.width / 32) * ceil(image.height / 32) * factor)

    return count


def _count_tiles(image: ImageInput) -> int:
    """For gpt-4o-mini: a fixed number, and more for each square of 512 x 512 pixels.

    Before it counts, OpenAI shrinks an image whose shorter side is above 768 pixels.
    """
    scale = min(1, 768 / min(image.width, image.height))
    tiles = ceil(image.width * scale / 512) * ceil(image.height * scale / 512)
    return 2833 + 5667 * tiles


# Upper limits for an image. They are only used to reserve money: what is charged in the
# end comes from OpenAI. Valid up to 2048 pixels per side, and ours are smaller.
HIGHEST_IMAGE_TOKENS: dict[OpenAIModel, Callable[[ImageInput], int]] = {
    # OpenAI has not published the factor of Luna. The other current models have 1.2, and
    # 2.46 is the highest one in the list.
    "gpt-6-luna": _count_patches(2.5),
    "gpt-4o-mini": _count_tiles,
}
EXPECTED_IMAGE_TOKENS: dict[OpenAIModel, Callable[[ImageInput], int]] = {
    # Our first real image had a factor between 1.18 and 1.21 (see NOTES.md, Phase 6.1).
    "gpt-6-luna": _count_patches(1.25),
    "gpt-4o-mini": _count_tiles,
}


def calculate_cost(price: Price, usage: TokenUsage) -> Decimal:
    """Return the cost in dollars. Decimal, because float cannot store 0.1 exactly."""
    plain_tokens = usage.input_tokens - usage.cached_tokens - usage.cache_write_tokens
    input_cost = (
        plain_tokens * price.input
        + usage.cached_tokens * price.cached_input
        + usage.cache_write_tokens * price.cache_write
    )
    output_cost = usage.output_tokens * price.output
    if usage.input_tokens > _LONG_PROMPT_TOKENS:
        input_cost *= _LONG_INPUT_FACTOR
        output_cost *= _LONG_OUTPUT_FACTOR
    return ((input_cost + output_cost) / _MILLION).quantize(_SMALLEST_STEP)


@dataclass(frozen=True)
class Charge:
    """What was used and what it costs, for one attempt or several together."""

    input_tokens: int
    output_tokens: int
    cost: Decimal
    audio_seconds: Decimal = Decimal(0)  # sound has seconds instead of tokens

    def times(self, attempts: int) -> "Charge":
        return Charge(
            self.input_tokens * attempts,
            self.output_tokens * attempts,
            self.cost * attempts,
            self.audio_seconds * attempts,
        )

    def plus(self, other: "Charge") -> "Charge":
        return Charge(
            self.input_tokens + other.input_tokens,
            self.output_tokens + other.output_tokens,
            self.cost + other.cost,
            self.audio_seconds + other.audio_seconds,
        )


@dataclass(frozen=True)
class CallCost:
    """What we know about the cost of a call before we make it."""

    expected: Decimal  # about what it will cost
    reserved: Decimal  # what must be free at the moment when it starts


def calculate_budget(calls: Iterable[CallCost]) -> Decimal:
    """Return how much must be free to make all these calls, one after the other.

    Most of each reservation comes back before the next call. So this is far less than all
    reservations together.
    """
    spent = needed = Decimal(0)
    for call in calls:
        needed = max(needed, spent + call.reserved)
        spent += call.expected
    return max(needed, spent)


def charge_for(price: Price, usage: TokenUsage) -> Charge:
    return Charge(usage.input_tokens, usage.output_tokens, calculate_cost(price, usage))


def charge_for_audio(price_per_minute: Decimal, seconds: Decimal) -> Charge:
    cost = (seconds * price_per_minute / 60).quantize(_SMALLEST_STEP)
    return Charge(0, 0, cost, audio_seconds=seconds)


def _bytes(text: str) -> int:
    return len(text.encode("utf-8", "surrogatepass"))


def _message_bytes(message: ChatMessage) -> int:
    """All text of a message that the model reads, with the calls it has made itself."""
    size = _bytes(message.content) + _bytes(message.tool_call_id or "")
    for call in message.tool_calls:
        size += _bytes(call.id) + _bytes(call.name) + _bytes(call.arguments)
    return size


def _tools_bytes(tools: Sequence[ToolSpec]) -> int:
    """The descriptions of the tools as JSON. OpenAI writes them shorter than that."""
    return sum(
        _bytes(tool.name) + _bytes(tool.description) + len(json.dumps(tool.parameters))
        for tool in tools
    )


def _extra_tokens(messages: Sequence[ChatMessage], tools: Sequence[ToolSpec]) -> int:
    calls = sum(len(message.tool_calls) for message in messages)
    return len(messages) * _EXTRA_TOKENS_PER_MESSAGE + (len(tools) + calls) * _EXTRA_TOKENS_PER_TOOL


def highest_usage(
    messages: Sequence[ChatMessage],
    max_output_tokens: int,
    count_image: Callable[[ImageInput], int] | None = None,
    *,
    tools: Sequence[ToolSpec] = (),
) -> TokenUsage:
    """Return token counts that one attempt with these messages cannot exceed.

    A token is at least one byte of text, so there are never more tokens than bytes. All
    input counts as written to the cache, which is the most expensive kind. `count_image`
    is the highest_image_tokens() of the model, and needed if there are images. `tools`
    are the ones that the call offers: the model reads them as a part of the prompt.
    """
    input_tokens = (
        sum(_message_bytes(message) for message in messages)
        + _tools_bytes(tools)
        + _extra_tokens(messages, tools)
    )
    for image in [image for message in messages for image in message.images]:
        if count_image is None:
            raise ValueError("Without count_image, images would look free")
        input_tokens += count_image(image)
    return TokenUsage(input_tokens, max_output_tokens, cache_write_tokens=input_tokens)


def expected_usage(
    messages: Sequence[ChatMessage],
    max_output_tokens: int,
    count_image: Callable[[ImageInput], int],
    *,
    tools: Sequence[ToolSpec] = (),
) -> TokenUsage:
    """Return about what one attempt with these messages will use, rather too much.

    Our prompts have more than 4 bytes per token, and answers rarely need half of the limit.
    """
    text_bytes = sum(_message_bytes(message) for message in messages) + _tools_bytes(tools)
    input_tokens = ceil(text_bytes / 3) + sum(
        count_image(image) for message in messages for image in message.images
    )
    return TokenUsage(input_tokens, max_output_tokens // 2, cache_write_tokens=input_tokens)
