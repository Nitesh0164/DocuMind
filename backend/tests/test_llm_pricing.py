"""Tests for the cost of a call."""

from decimal import Decimal
from typing import get_args

import pytest

from app.core.config import OpenAIModel
from app.llm.base import TokenUsage
from app.llm.openai_provider import _REASONING
from app.llm.pricing import PRICES, calculate_cost

MILLION = 1_000_000


def test_every_allowed_model_has_a_price_and_a_reasoning_setting() -> None:
    assert set(get_args(OpenAIModel)) == PRICES.keys() == _REASONING.keys()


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
