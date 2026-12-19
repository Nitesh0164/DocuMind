"""Tests for the limits of one run of the agent: model calls and money."""

from decimal import Decimal

import pytest

from app.services.agent.budget import RunBudget, RunLimitError
from tests.agent_fakes import Spent

SMALL = Decimal("0.001")


def make_budget(spent: Spent, kept: str = "0.005", calls: int = 5) -> RunBudget:
    return RunBudget(
        spent, max_cost=Decimal("0.01"), kept_for_answer=Decimal(kept), max_model_calls=calls
    )


async def test_last_model_call_is_kept_for_the_answer() -> None:
    budget = make_budget(Spent())

    for _ in range(4):
        await budget.take_model_call(SMALL)
    with pytest.raises(RunLimitError) as refused:
        await budget.take_model_call(SMALL)  # a tool, or one more step
    assert refused.value.limit == "model_calls"
    assert (budget.model_calls, budget.model_calls_left) == (4, 1)

    await budget.take_model_call(SMALL, is_answer=True)

    assert budget.model_calls_left == 0
    with pytest.raises(RunLimitError):
        await budget.take_model_call(SMALL, is_answer=True)  # there is no sixth call


@pytest.mark.parametrize(
    ("spent", "reserved", "fits"),
    [
        ("0", "0.005", True),  # 0.005 + 0.005 kept = the limit exactly
        ("0", "0.0050001", False),
        ("0.004", "0.001", True),
        ("0.004", "0.0011", False),  # what is spent counts
        ("0.0051", "0", False),  # nothing more, even if it is free
    ],
)
async def test_every_other_call_must_leave_the_money_for_the_answer(
    spent: str, reserved: str, fits: bool
) -> None:
    budget = make_budget(Spent(spent))

    if fits:
        await budget.take_model_call(Decimal(reserved))
        assert budget.model_calls == 1
    else:
        with pytest.raises(RunLimitError) as refused:
            await budget.take_model_call(Decimal(reserved))
        assert refused.value.limit == "cost"
        assert budget.model_calls == 0  # a call that was refused is not counted


async def test_answer_may_use_the_money_that_was_kept_for_it_but_no_more() -> None:
    budget = make_budget(Spent("0.005"))

    await budget.take_model_call(Decimal("0.005"), is_answer=True)

    with pytest.raises(RunLimitError):
        await make_budget(Spent("0.005")).take_model_call(Decimal("0.0051"), is_answer=True)


async def test_cost_of_other_work_is_checked_without_counting_a_model_call() -> None:
    spent = Spent()
    budget = make_budget(spent)

    await budget.check_cost(Decimal("0.000006"))  # for example an embedding

    assert budget.model_calls == 0
    spent.value = Decimal("0.005")
    with pytest.raises(RunLimitError):
        await budget.check_cost(Decimal("0.000006"))


async def test_what_cannot_be_checked_is_not_bought() -> None:
    spent = Spent()
    spent.problem = ConnectionError("database down")
    budget = make_budget(spent)

    with pytest.raises(ConnectionError):
        await budget.take_model_call(SMALL)

    assert budget.model_calls == 0


def test_money_for_the_answer_must_fit_into_the_limit() -> None:
    with pytest.raises(ValueError, match="fit into the limit"):
        make_budget(Spent(), kept="0.0101")
