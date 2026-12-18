"""What the tools of the agent need from PostgreSQL and ChromaDB, with the real servers.

The web search service and OpenAI are fakes. No test reaches a paid service.
"""

import asyncio
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from pydantic import HttpUrl
from sqlalchemy import select, text
from structlog.contextvars import bound_contextvars

from app.llm.base import ChatMessage
from app.llm.tracing import LLMTracer
from app.models import UsageLog, User, UserRole
from app.services.agent.budget import RunBudget, RunLimitError, spent_by_execution
from app.services.cost_guard import CostGuard
from app.services.llm import LLMService
from app.services.web_search import OPERATION, WebSearchLimitError, WebSearchService
from app.vectorstore.chroma import ChromaStore, ChunkText, Index
from app.websearch.base import WebResult, WebSearchError
from tests.integration.conftest import Sessions
from tests.llm_fakes import FakeOpenAI, answer

pytestmark = pytest.mark.integration

PAGE = WebResult("A page", "https://example.org/a", "Text.")


class FakeWeb:
    """A search service that waits until the test lets it answer."""

    name = "tavily"
    model = "search-basic"

    def __init__(self) -> None:
        self.queries: list[str] = []
        self.problem: Exception | None = None
        self.arrived = asyncio.Semaphore(0)  # acquire() waits for the next search
        self.may_answer = asyncio.Event()
        self.may_answer.set()

    async def search(self, query: str) -> list[WebResult]:
        self.queries.append(query)
        self.arrived.release()
        await self.may_answer.wait()
        if self.problem:
            raise self.problem
        return [PAGE]


async def add_user(sessions: Sessions, email: str) -> UUID:
    async with sessions() as session:
        user = User(email=email, password_hash="x", role=UserRole.USER)  # noqa: S106
        session.add(user)
        await session.commit()
    return user.id


@pytest.fixture
async def user_id(sessions: Sessions) -> UUID:
    return await add_user(sessions, "a@example.com")


async def read_rows(sessions: Sessions) -> list[UsageLog]:
    async with sessions() as session:
        return list(await session.scalars(select(UsageLog).order_by(UsageLog.created_at)))


def make_service(sessions: Sessions, web: FakeWeb, per_day: int = 5, per_month: int = 300) -> Any:  # noqa: ANN401
    return WebSearchService(sessions, web, per_user_per_day=per_day, per_month=per_month)


def make_llm(sessions: Sessions, openai: FakeOpenAI) -> LLMService:
    tracer = LLMTracer(None, capture_content=False)
    return LLMService(openai.provider(), tracer, CostGuard(sessions, Decimal(1)))


async def outcomes(calls: list[Any]) -> list[str]:  # noqa: ANN401
    results = await asyncio.gather(*calls, return_exceptions=True)
    return sorted("ok" if isinstance(result, list) else type(result).__name__ for result in results)


# --- The limits of the web search


async def test_search_is_recorded_as_a_free_row_of_the_run(
    sessions: Sessions, user_id: UUID
) -> None:
    web = FakeWeb()

    with bound_contextvars(execution_id="run-1"):
        results = await make_service(sessions, web).search(user_id, "notice period")

    assert results == [PAGE]
    assert web.queries == ["notice period"]
    (row,) = await read_rows(sessions)
    assert (row.user_id, row.operation, row.provider, row.model) == (
        user_id,
        "web_search",
        "tavily",
        "search-basic",
    )
    assert (row.cost_usd, row.input_tokens, row.output_tokens) == (Decimal(0), 0, 0)
    assert (row.is_estimate, row.request_id) == (False, "run-1")


async def test_daily_limit_of_a_user_holds_when_many_searches_start_at_once(
    sessions: Sessions, user_id: UUID
) -> None:
    web = FakeWeb()
    web.may_answer.clear()  # all searches are under way at the same time
    service = make_service(sessions, web, per_day=5)

    calls = [asyncio.create_task(service.search(user_id, f"query {n}")) for n in range(12)]
    waiting = set(calls)
    while len(waiting) > 5:
        _, waiting = await asyncio.wait(waiting, return_when=asyncio.FIRST_COMPLETED)
    # Seven were refused before anything was sent, and five wait for the answer.
    assert len(web.queries) == 5
    assert len(await read_rows(sessions)) == 5
    web.may_answer.set()

    assert await outcomes(calls) == ["WebSearchLimitError"] * 7 + ["ok"] * 5
    assert len(await read_rows(sessions)) == 5


async def test_monthly_limit_counts_all_users_together(sessions: Sessions, user_id: UUID) -> None:
    other_id = await add_user(sessions, "b@example.com")
    web = FakeWeb()
    service = make_service(sessions, web, per_day=5, per_month=3)

    calls = [service.search(user, "query") for user in (user_id, other_id) * 3]

    assert await outcomes(calls) == ["WebSearchLimitError"] * 3 + ["ok"] * 3
    assert len(web.queries) == 3
    with pytest.raises(WebSearchLimitError) as refused:
        await service.search(other_id, "query")
    assert refused.value.limit == "month"


async def test_limit_of_one_user_does_not_stop_another(sessions: Sessions, user_id: UUID) -> None:
    other_id = await add_user(sessions, "b@example.com")
    service = make_service(sessions, FakeWeb(), per_day=1)
    await service.search(user_id, "query")

    with pytest.raises(WebSearchLimitError) as refused:
        await service.search(user_id, "query")
    assert refused.value.limit == "user_day"

    assert await service.search(other_id, "query") == [PAGE]


async def test_only_this_month_and_this_day_count(sessions: Sessions, user_id: UUID) -> None:
    service = make_service(sessions, FakeWeb(), per_day=1, per_month=1)
    await service.search(user_id, "query")
    async with sessions() as session:
        await session.execute(
            text(
                "UPDATE usage_logs SET created_at ="
                " date_trunc('month', now(), 'UTC') - interval '1 second'"
            )
        )
        await session.commit()

    assert await service.search(user_id, "query") == [PAGE]  # last month is over


async def test_other_usage_rows_do_not_use_up_searches(sessions: Sessions, user_id: UUID) -> None:
    openai = FakeOpenAI(answer())
    llm = LLMService(
        openai.provider(), LLMTracer(None, capture_content=False), CostGuard(sessions, Decimal(1))
    )
    await llm.complete([ChatMessage("user", "Hello")], operation="chat", user_id=user_id)

    assert await make_service(sessions, FakeWeb(), per_day=1, per_month=1).search(
        user_id, "query"
    ) == [PAGE]


@pytest.mark.parametrize(("counted", "rows"), [(False, 0), (True, 1)])
async def test_failed_search_counts_unless_the_service_has_certainly_not_searched(
    sessions: Sessions, user_id: UUID, counted: bool, rows: int
) -> None:
    web = FakeWeb()
    web.problem = WebSearchError(counted=counted)

    with pytest.raises(WebSearchError):
        await make_service(sessions, web).search(user_id, "query")

    kept = await read_rows(sessions)
    assert len(kept) == rows
    assert all(row.operation == OPERATION and not row.is_estimate for row in kept)


async def test_search_that_is_given_up_still_counts(sessions: Sessions, user_id: UUID) -> None:
    web = FakeWeb()
    web.may_answer.clear()
    service = make_service(sessions, web, per_day=1)
    call = asyncio.create_task(service.search(user_id, "query"))
    await web.arrived.acquire()

    call.cancel()  # for example: the tool took too long
    await asyncio.wait([call])

    (row,) = await read_rows(sessions)
    assert row.is_estimate  # we do not know how it ended
    with pytest.raises(WebSearchLimitError):
        await service.search(user_id, "query")


# --- The budget of a run reads the rows of the cost guard


async def test_budget_of_a_run_counts_what_the_cost_guard_recorded_for_it(
    sessions: Sessions, user_id: UUID
) -> None:
    usage = {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}
    openai = FakeOpenAI(answer(usage=usage), answer(usage=usage))
    llm = LLMService(
        openai.provider(), LLMTracer(None, capture_content=False), CostGuard(sessions, Decimal(1))
    )
    messages = [ChatMessage("user", "Hello")]
    with bound_contextvars(execution_id="run-1"):
        await llm.complete(messages, operation="agent", user_id=user_id, max_attempts=2)
        await make_service(sessions, FakeWeb()).search(user_id, "query")  # free
    with bound_contextvars(execution_id="run-2"):
        await llm.complete(messages, operation="agent", user_id=user_id, max_attempts=2)

    read_spent = spent_by_execution(sessions, user_id, "run-1")

    one_call = Decimal("0.0000035")  # 10 input and 5 output tokens of gpt-6-luna
    assert await read_spent() == one_call  # not the call of the other run
    assert await spent_by_execution(sessions, uuid4(), "run-1")() == 0  # not for another user
    budget = RunBudget(read_spent, max_cost=Decimal("0.001"), kept_for_answer=Decimal("0.0005"))
    await budget.take_model_call(Decimal("0.0004965"))  # exactly what is left
    with pytest.raises(RunLimitError):
        await budget.take_model_call(Decimal("0.0004966"))


# --- Reading the beginning of a document from ChromaDB


async def test_first_chunks_of_the_valid_index_are_read_in_order(collection: Any) -> None:  # noqa: ANN401
    store = ChromaStore(HttpUrl("http://127.0.0.1:8001"), collection.name)
    index = Index(uuid4(), uuid4(), uuid4(), "report.pdf", "pdf", "model-1")
    chunks = [ChunkText(position, position + 1, f"Part {position}") for position in range(6)]
    # Saved in another order, and next to an older index of the same document.
    await store.save(index, chunks[::-1], [[0.1, 0.2]] * 6)
    old = Index(uuid4(), index.owner_id, index.document_id, "report.pdf", "pdf", "model-1")
    await store.save(old, [ChunkText(0, 1, "An old text")], [[0.1, 0.2]])

    found, total = await store.load_texts(index.owner_id, index.document_id, index.id, 4)

    assert found == chunks[:4]
    assert total == 6
    # Somebody else gets nothing, even with the right IDs of the document and the index.
    assert await store.load_texts(uuid4(), index.document_id, index.id, 4) == ([], 0)
