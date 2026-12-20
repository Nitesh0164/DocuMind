"""What the tools of the agent need from PostgreSQL and ChromaDB, with the real servers.

The web search service and OpenAI are fakes. No test reaches a paid service.
"""

import asyncio
import json
from contextlib import aclosing
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from pydantic import HttpUrl
from sqlalchemy import select, text
from structlog.contextvars import bound_contextvars

from app.llm.base import ChatMessage
from app.llm.tracing import LLMTracer
from app.models import ContentType, Document, DocumentStatus, UsageLog, User, UserRole
from app.repositories.usage import UsageRepository
from app.services.agent.budget import RunBudget, RunLimitError, spent_by_execution
from app.services.agent.service import AgentAnswer, AgentBudgetError, AgentService
from app.services.agent.tools import Toolbox
from app.services.cost_guard import CostGuard
from app.services.llm import LLMService
from app.services.web_search import OPERATION, WebSearchLimitError, WebSearchService
from app.vectorstore.chroma import ChromaStore, ChunkText, Index
from app.websearch.base import WebResult, WebSearchError
from tests.conftest import ReadLogs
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


# --- The loop of the agent with the real cost guard and the real documents


async def add_document(
    sessions: Sessions, owner_id: UUID, filename: str, status: DocumentStatus
) -> Document:
    ready = status is DocumentStatus.READY
    async with sessions() as session:
        row = Document(
            owner_id=owner_id,
            filename=filename,
            type=ContentType.PDF,
            size_bytes=10,
            file_hash=uuid4().hex * 2,
            storage_key=uuid4().hex,
            status=status,
            claim_id=uuid4() if ready else None,
        )
        session.add(row)
        await session.commit()
    return row


def says(content: str) -> Any:  # noqa: ANN401
    message = {"role": "assistant", "content": content}
    usage = {"prompt_tokens": 900, "completion_tokens": 20, "total_tokens": 920}
    return answer(choices=[{"index": 0, "finish_reason": "stop", "message": message}], usage=usage)


def make_agent(sessions: Sessions, openai: FakeOpenAI, daily_limit: str = "0.025") -> AgentService:
    tracer = LLMTracer(None, capture_content=False)
    llm = LLMService(openai.provider(), tracer, CostGuard(sessions, Decimal(daily_limit)))
    return AgentService(sessions, llm, Toolbox([]), max_cost=Decimal("0.01"))


async def run_agent(agent: AgentService, user_id: UUID, execution_id: str) -> AgentAnswer:
    events = agent.answer(user_id, "Hello?", web_search=False, execution_id=execution_id)
    async with aclosing(events):
        async for event in events:
            if isinstance(event, AgentAnswer):
                return event
    raise AssertionError("no answer")


async def test_run_lists_only_the_ready_documents_of_its_user(
    sessions: Sessions, user_id: UUID
) -> None:
    other_id = await add_user(sessions, "b@example.com")
    await add_document(sessions, user_id, "old.pdf", DocumentStatus.READY)
    newest = await add_document(sessions, user_id, "new.pdf", DocumentStatus.READY)
    await add_document(sessions, user_id, "waiting.pdf", DocumentStatus.QUEUED)
    await add_document(sessions, other_id, "secret.pdf", DocumentStatus.READY)
    openai = FakeOpenAI(says("NO_ANSWER"))

    await run_agent(make_agent(sessions, openai), user_id, "run-1")

    content = json.loads(openai.requests[0]["messages"][1]["content"])
    assert content["documents"] == [
        {"name": "D1", "file": "new.pdf", "type": "pdf"},
        {"name": "D2", "file": "old.pdf", "type": "pdf"},
    ]
    assert "more_documents" not in content
    documents, more = await make_agent(sessions, FakeOpenAI())._list_documents(user_id)
    assert (documents[0].id, documents[0].index_id, more) == (newest.id, newest.claim_id, 0)


async def test_cost_of_a_run_is_in_the_usage_rows_of_its_execution(
    sessions: Sessions, user_id: UUID
) -> None:
    openai = FakeOpenAI(says("NO_ANSWER"))

    result = await run_agent(make_agent(sessions, openai), user_id, "run-1")

    assert (result.refused, result.model_calls) == (True, 1)
    (row,) = await read_rows(sessions)
    assert (row.operation, row.request_id, row.is_estimate) == ("agent", "run-1", False)
    assert row.cost_usd == Decimal("0.0001")  # 900 input and 20 output tokens
    assert await spent_by_execution(sessions, user_id, "run-1")() == row.cost_usd


async def test_run_does_not_start_if_the_day_cannot_pay_for_a_whole_run(
    sessions: Sessions, user_id: UUID
) -> None:
    openai = FakeOpenAI(says("NO_ANSWER"), says("never sent"))
    agent = make_agent(sessions, openai, daily_limit="0.0101")
    await run_agent(agent, user_id, "run-1")  # costs 0.0001, so 0.01 is still free

    await run_agent(make_agent(sessions, openai, daily_limit="0.0101"), user_id, "run-2")
    with pytest.raises(AgentBudgetError):
        await run_agent(agent, user_id, "run-3")  # 0.0002 are spent now

    assert len(openai.requests) == 2
    assert len(await read_rows(sessions)) == 2


# --- The web search when its own bookkeeping fails


async def fail(*args: object, **kwargs: object) -> None:
    raise OSError("the database is gone")


async def test_results_are_worth_more_than_the_row_that_counts_them(
    sessions: Sessions, user_id: UUID, monkeypatch: pytest.MonkeyPatch, read_logs: ReadLogs
) -> None:
    web = FakeWeb()
    expected = await FakeWeb().search("query")
    monkeypatch.setattr(UsageRepository, "settle", fail)

    results = await make_service(sessions, web).search(user_id, "query")

    assert results == expected  # the search is done and paid, so its results are used
    [row] = await read_rows(sessions)
    # The row was saved before the search. It stays, so the search still counts.
    assert (row.operation, row.is_estimate) == (OPERATION, True)
    assert "usage_not_settled" in str(read_logs())


async def test_search_that_failed_reports_its_own_error_if_the_row_cannot_be_removed(
    sessions: Sessions, user_id: UUID, monkeypatch: pytest.MonkeyPatch, read_logs: ReadLogs
) -> None:
    web = FakeWeb()
    web.problem = WebSearchError(counted=False)
    monkeypatch.setattr(UsageRepository, "delete", fail)

    with pytest.raises(WebSearchError):  # and not the OSError of the database
        await make_service(sessions, web).search(user_id, "query")

    # We rather count too much than too little: the row is still there.
    assert len(await read_rows(sessions)) == 1
    assert "usage_not_released" in str(read_logs())
