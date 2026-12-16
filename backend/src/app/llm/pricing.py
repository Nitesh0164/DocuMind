"""What a call costs.

Checked on 2026-12-16: https://developers.openai.com/api/docs/pricing
"""

from decimal import Decimal

from app.core.config import OpenAIModel
from app.llm.base import Price, TokenUsage

_MILLION = 1_000_000
# usage_logs.cost_usd stores 8 decimal places.
_SMALLEST_STEP = Decimal("0.00000001")

# A very long prompt makes the whole call more expensive.
_LONG_PROMPT_TOKENS = 272_000
_LONG_INPUT_FACTOR = Decimal("2")
_LONG_OUTPUT_FACTOR = Decimal("1.5")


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
