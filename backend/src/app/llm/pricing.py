"""What a call costs.

Checked on 2026-12-16: https://developers.openai.com/api/docs/pricing
"""

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from app.core.config import OpenAIEmbeddingModel, OpenAIModel
from app.llm.base import ChatMessage, Price, TokenUsage

_MILLION = 1_000_000
# usage_logs.cost_usd stores 8 decimal places.
_SMALLEST_STEP = Decimal("0.00000001")

# A very long prompt makes the whole call more expensive.
_LONG_PROMPT_TOKENS = 272_000
_LONG_INPUT_FACTOR = Decimal("2")
_LONG_OUTPUT_FACTOR = Decimal("1.5")

# Generous room for what OpenAI adds around each message, such as its role.
_EXTRA_TOKENS_PER_MESSAGE = 20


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
    """Tokens and what they cost, for one attempt or several together."""

    input_tokens: int
    output_tokens: int
    cost: Decimal

    def times(self, attempts: int) -> "Charge":
        return Charge(
            self.input_tokens * attempts, self.output_tokens * attempts, self.cost * attempts
        )

    def plus(self, other: "Charge") -> "Charge":
        return Charge(
            self.input_tokens + other.input_tokens,
            self.output_tokens + other.output_tokens,
            self.cost + other.cost,
        )


def charge_for(price: Price, usage: TokenUsage) -> Charge:
    return Charge(usage.input_tokens, usage.output_tokens, calculate_cost(price, usage))


def highest_usage(messages: Sequence[ChatMessage], max_output_tokens: int) -> TokenUsage:
    """Return token counts that one attempt with these messages cannot exceed.

    A token is at least one byte of text, so there are never more tokens than bytes. All
    input counts as written to the cache, which is the most expensive kind.
    """
    input_tokens = sum(
        len(message.content.encode("utf-8", "surrogatepass")) + _EXTRA_TOKENS_PER_MESSAGE
        for message in messages
    )
    return TokenUsage(input_tokens, max_output_tokens, cache_write_tokens=input_tokens)
