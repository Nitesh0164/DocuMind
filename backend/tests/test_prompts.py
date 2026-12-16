"""Tests for the prompt registry."""

import pytest

from app.llm.prompts import Prompt, build_registry

PROMPT = Prompt("price_check", "v3", "Is $$5 right for $item? Reply as {json}.")


def test_values_are_filled_in_and_never_interpreted() -> None:
    assert PROMPT.label == "price_check@v3"
    assert PROMPT.render(item="$item {x}") == "Is $5 right for $item {x}? Reply as {json}."


@pytest.mark.parametrize("values", [{}, {"itme": "tea"}, {"item": "tea", "extra": "x"}])
def test_missing_or_unknown_value_is_refused(values: dict[str, str]) -> None:
    with pytest.raises(ValueError, match="price_check@v3 needs"):
        PROMPT.render(**values)


def test_a_name_can_be_used_only_once() -> None:
    assert build_registry(PROMPT) == {"price_check": PROMPT}
    with pytest.raises(ValueError, match="same name"):
        build_registry(PROMPT, Prompt("price_check", "v4", "Other text"))
