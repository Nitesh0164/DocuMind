"""Keeps one run of the agent below its limits for model calls and for money.

The daily limit of the user is checked by the cost guard at every call, as always. This is a
second and smaller limit, only for the run.

What the run has cost so far is not counted here. It is read from the usage rows, the same
rows that the cost guard writes. So nothing can be forgotten: embeddings, retries, calls
that a tool made, and money that is still reserved after a call that failed.
"""

from collections.abc import Awaitable, Callable
from decimal import Decimal
from typing import Literal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.logging import get_logger
from app.repositories.usage import UsageRepository
from app.services.agent.limits import MAX_MODEL_CALLS

logger = get_logger(__name__)

ReadSpent = Callable[[], Awaitable[Decimal]]


class RunLimitError(Exception):
    """The run may not make this call. Nothing was reserved or spent for it."""

    def __init__(self, limit: Literal["model_calls", "cost"]) -> None:
        super().__init__()
        self.limit = limit


def spent_by_execution(
    session_factory: async_sessionmaker[AsyncSession], user_id: UUID, execution_id: str
) -> ReadSpent:
    """Reads the cost of all usage rows of one run. The caller must have bound
    `execution_id` for the logs, because that is how the cost guard marks the rows."""

    async def read() -> Decimal:
        async with session_factory() as session:
            cost, _ = await UsageRepository(session).cost_of_execution(user_id, execution_id)
        return cost

    return read


class RunBudget:
    """Ask it before every call that costs money. The calls of a run never overlap, so
    between the question and the call nothing else can spend.

    `kept_for_answer` is the money that the last call, the answer, can reserve. Every other
    call must leave that much. One model call is kept for the answer in the same way.
    """

    def __init__(
        self,
        read_spent: ReadSpent,
        *,
        max_cost: Decimal,
        kept_for_answer: Decimal,
        max_model_calls: int = MAX_MODEL_CALLS,
    ) -> None:
        if not 0 <= kept_for_answer <= max_cost:
            raise ValueError("The money for the answer must fit into the limit of the run")
        self._read_spent = read_spent
        self._max_cost = max_cost
        self._kept_for_answer = kept_for_answer
        self._max_model_calls = max_model_calls
        self.model_calls = 0

    @property
    def model_calls_left(self) -> int:
        """Including the one for the answer."""
        return self._max_model_calls - self.model_calls

    async def check_cost(self, reserved: Decimal, *, is_answer: bool = False) -> None:
        """Raise RunLimitError if a call that reserves this much does not fit.

        `reserved` must be what the cost guard will reserve: the highest cost of all
        attempts. An error while reading the costs also stops the call.
        """
        spent = await self._read_spent()
        kept = Decimal(0) if is_answer else self._kept_for_answer
        if spent + reserved + kept > self._max_cost:
            logger.warning(
                "agent_cost_limit_reached",
                spent_usd=f"{spent:f}",
                needed_usd=f"{reserved:f}",
                kept_usd=f"{kept:f}",
            )
            raise RunLimitError("cost")

    async def take_model_call(self, reserved: Decimal, *, is_answer: bool = False) -> None:
        """Count one call of the chat model, or raise RunLimitError."""
        kept = 0 if is_answer else 1
        if self.model_calls + 1 + kept > self._max_model_calls:
            logger.warning("agent_call_limit_reached", model_calls=self.model_calls)
            raise RunLimitError("model_calls")
        await self.check_cost(reserved, is_answer=is_answer)
        self.model_calls += 1
