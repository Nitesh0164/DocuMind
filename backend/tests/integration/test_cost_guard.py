"""The daily limit and usage rows with the real test database. OpenAI is a fake."""

import asyncio
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from itertools import islice
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlalchemy.pool import AsyncAdaptedQueuePool

from app.llm.base import ChatMessage, LLMError
from app.llm.pricing import PRICES, charge_for, highest_usage
from app.llm.tracing import LLMTracer
from app.main import create_app
from app.models import UsageLog, User, UserRole
from app.repositories.usage import UsageRepository
from app.services.cost_guard import (
    CostGuard,
    DailyLimitError,
    TooExpensiveError,
    TotalLimitError,
)
from app.services.llm import LLMService
from tests.conftest import ReadLogs
from tests.integration.conftest import Sessions, migrate
from tests.llm_fakes import ANSWER, FakeOpenAI, answer, error

pytestmark = pytest.mark.integration

MESSAGES = [ChatMessage("user", "Hello")]
HIGHEST = charge_for(PRICES["gpt-6-luna"], highest_usage(MESSAGES, 1000))  # per attempt
RESERVED = HIGHEST.times(3)  # one call can take three attempts
SMALL_USAGE = {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}
SMALL_COST = Decimal("0.0000035")
PLENTY = Decimal(1)


@pytest.fixture
async def user_id(sessions: Sessions) -> UUID:
    return await add_user(sessions, "a@example.com")


async def add_user(sessions: Sessions, email: str) -> UUID:
    async with sessions() as session:
        user = User(email=email, password_hash="x", role=UserRole.USER)  # noqa: S106
        session.add(user)
        await session.commit()
    return user.id


async def read_rows(sessions: Sessions) -> list[UsageLog]:
    async with sessions() as session:
        return list(await session.scalars(select(UsageLog)))


def make_service(sessions: Sessions, openai: FakeOpenAI, limit: Decimal = PLENTY) -> LLMService:
    tracer = LLMTracer(None, capture_content=False)
    return LLMService(openai.provider(), tracer, CostGuard(sessions, limit))


async def test_estimate_is_replaced_by_the_real_numbers(sessions: Sessions, user_id: UUID) -> None:
    openai = FakeOpenAI(answer(usage=SMALL_USAGE))
    openai.may_answer.clear()
    call = asyncio.create_task(
        make_service(sessions, openai).complete(MESSAGES, operation="chat", user_id=user_id)
    )
    await openai.arrived.acquire()

    (row,) = await read_rows(sessions)
    assert (row.is_estimate, row.cost_usd) == (True, RESERVED.cost)
    assert (row.input_tokens, row.output_tokens) == (RESERVED.input_tokens, 3000)

    openai.may_answer.set()
    await call

    (row,) = await read_rows(sessions)
    assert (row.is_estimate, row.cost_usd) == (False, SMALL_COST)
    assert (row.input_tokens, row.output_tokens) == (10, 5)
    assert (row.user_id, row.operation, row.provider) == (user_id, "chat", "openai")


async def test_simultaneous_calls_cannot_exceed_the_limit(
    engine: AsyncEngine, sessions: Sessions, user_id: UUID
) -> None:
    openai = FakeOpenAI(*[answer(usage=SMALL_USAGE) for _ in range(20)])
    openai.may_answer.clear()
    service = make_service(sessions, openai, limit=RESERVED.cost * 3)

    calls = [
        asyncio.create_task(service.complete(MESSAGES, operation="chat", user_id=user_id))
        for _ in range(20)
    ]
    async with asyncio.timeout(20):
        for finished in islice(asyncio.as_completed(calls), 17):
            with pytest.raises(DailyLimitError):
                await finished
        for _ in range(3):
            await openai.arrived.acquire()

    assert len(openai.requests) == 3
    # Nothing in the database is held while the model is working.
    assert isinstance(engine.pool, AsyncAdaptedQueuePool)
    assert engine.pool.checkedout() == 0

    openai.may_answer.set()
    await asyncio.wait(calls)
    assert [row.is_estimate for row in await read_rows(sessions)] == [False] * 3


async def test_limit_counts_only_this_user_and_only_today(
    sessions: Sessions, user_id: UUID
) -> None:
    other_id = await add_user(sessions, "b@example.com")
    midnight = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)

    async def spend(who: UUID, when: datetime) -> None:
        async with sessions() as session:
            session.add(
                UsageLog(
                    user_id=who,
                    operation="chat",
                    provider="openai",
                    model="gpt-6-luna",
                    input_tokens=1,
                    output_tokens=1,
                    cost_usd=PLENTY,
                    latency_ms=1,
                    created_at=when,
                )
            )
            await session.commit()

    async def ask(who: UUID | None) -> None:
        openai = FakeOpenAI(answer(usage=SMALL_USAGE))
        await make_service(sessions, openai).complete(MESSAGES, operation="chat", user_id=who)

    await spend(user_id, midnight - timedelta(seconds=1))
    await spend(other_id, midnight)

    await ask(user_id)
    await ask(None)  # no user, no limit
    with pytest.raises(DailyLimitError):
        await ask(other_id)


async def test_exactly_the_limit_is_allowed(sessions: Sessions, user_id: UUID) -> None:
    provider = FakeOpenAI().provider()
    guard = CostGuard(sessions, RESERVED.cost)

    await guard.reserve(provider, RESERVED, operation="chat", user_id=user_id)
    with pytest.raises(DailyLimitError):
        await guard.reserve(provider, RESERVED, operation="chat", user_id=user_id)


async def test_lock_does_not_block_other_rows_of_the_user(
    sessions: Sessions, user_id: UUID
) -> None:
    async with sessions() as locking, sessions() as other:
        await UsageRepository(locking).lock_user(user_id)
        await other.execute(text("SET LOCAL lock_timeout = '500ms'"))
        await other.execute(
            text("INSERT INTO chat_sessions (id, user_id, title) VALUES (:id, :user, 't')"),
            {"id": uuid4(), "user": user_id},
        )


async def test_refused_call_leaves_no_row(sessions: Sessions, user_id: UUID) -> None:
    with pytest.raises(LLMError):
        await make_service(sessions, FakeOpenAI(error(401))).complete(
            MESSAGES, operation="chat", user_id=user_id
        )

    assert await read_rows(sessions) == []


async def test_attempts_before_the_answer_use_up_the_daily_limit(
    sessions: Sessions, user_id: UUID
) -> None:
    """Two lost attempts, then an answer. The next call must see all three."""
    limit = RESERVED.cost + SMALL_COST
    openai = FakeOpenAI(error(500), error(500), answer(usage=SMALL_USAGE))
    await make_service(sessions, openai, limit).complete(
        MESSAGES, operation="chat", user_id=user_id
    )

    (row,) = await read_rows(sessions)
    assert (row.is_estimate, row.cost_usd) == (True, HIGHEST.cost * 2 + SMALL_COST)
    assert row.input_tokens == HIGHEST.input_tokens * 2 + 10
    assert row.output_tokens == 2005

    # Without the lost attempts, this call would fit exactly.
    blocked = FakeOpenAI(answer(usage=SMALL_USAGE))
    with pytest.raises(DailyLimitError):
        await make_service(sessions, blocked, limit).complete(
            MESSAGES, operation="chat", user_id=user_id
        )
    assert blocked.requests == []


async def test_estimate_stays_after_server_errors_and_after_cancelling(
    sessions: Sessions, user_id: UUID
) -> None:
    with pytest.raises(LLMError):
        await make_service(sessions, FakeOpenAI(*[error(500)] * 3)).complete(
            MESSAGES, operation="chat", user_id=user_id
        )

    openai = FakeOpenAI()
    openai.may_answer.clear()
    call = asyncio.create_task(
        make_service(sessions, openai).complete(MESSAGES, operation="chat", user_id=user_id)
    )
    await openai.arrived.acquire()
    call.cancel()
    with pytest.raises(asyncio.CancelledError):
        await call

    rows = await read_rows(sessions)
    assert [(row.is_estimate, row.cost_usd) for row in rows] == [(True, RESERVED.cost)] * 2


async def test_openai_is_not_asked_if_the_row_cannot_be_saved(sessions: Sessions) -> None:
    openai = FakeOpenAI(answer())

    with pytest.raises(IntegrityError):  # this user does not exist
        await make_service(sessions, openai).complete(MESSAGES, operation="chat", user_id=uuid4())

    assert openai.requests == []


@pytest.mark.parametrize(
    ("broken_step", "event"),
    [("settle", "usage_not_settled"), ("delete", "usage_not_released")],
)
async def test_estimate_stays_if_the_database_fails_after_the_call(
    sessions: Sessions,
    user_id: UUID,
    monkeypatch: pytest.MonkeyPatch,
    read_logs: ReadLogs,
    broken_step: str,
    event: str,
) -> None:
    async def fail(*args: object, **kwargs: object) -> None:
        raise ConnectionError("database is down")

    monkeypatch.setattr(UsageRepository, broken_step, fail)
    works = broken_step == "settle"
    service = make_service(sessions, FakeOpenAI(answer() if works else error(401)))

    if works:
        result = await service.complete(MESSAGES, operation="chat", user_id=user_id)
        assert result.text == ANSWER
    else:
        with pytest.raises(LLMError):  # the original error, not the one of the database
            await service.complete(MESSAGES, operation="chat", user_id=user_id)

    (row,) = await read_rows(sessions)
    assert (row.is_estimate, row.cost_usd) == (True, RESERVED.cost)
    assert event in [line["event"] for line in read_logs()]


async def test_usage_row_stays_when_the_request_is_rolled_back(
    sessions: Sessions, user_id: UUID
) -> None:
    async with sessions() as request_session:
        request_session.add(
            User(email="b@example.com", password_hash="x", role=UserRole.USER)  # noqa: S106
        )
        await request_session.flush()
        await make_service(sessions, FakeOpenAI(answer())).complete(
            MESSAGES, operation="chat", user_id=user_id
        )
        await request_session.rollback()  # something else in the request failed

    (row,) = await read_rows(sessions)
    assert row.cost_usd == Decimal("0.00017")


async def test_blocked_user_gets_a_clear_429(sessions: Sessions, user_id: UUID) -> None:
    service = make_service(sessions, FakeOpenAI(), limit=Decimal("0.00000001"))
    app: FastAPI = create_app()

    @app.get("/ask")  # the first real route that asks a model comes in Phase 3.3
    async def ask() -> str:
        return (await service.complete(MESSAGES, operation="chat", user_id=user_id)).text

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/ask")

    assert response.status_code == 429
    assert response.json()["code"] == "daily_limit_reached"
    assert int(response.headers["Retry-After"]) > 0


async def test_migration_keeps_existing_rows_as_real_costs(engine: AsyncEngine) -> None:
    async with engine.connect() as connection:
        transaction = await connection.begin()
        await connection.run_sync(migrate, "d36472cff5b8")
        await connection.execute(
            text(
                "INSERT INTO usage_logs (id, operation, provider, model, input_tokens,"
                " output_tokens, cost_usd, latency_ms)"
                " VALUES (gen_random_uuid(), 'chat', 'openai', 'm', 13, 5, 0.0000038, 2848)"
            )
        )
        await connection.run_sync(migrate, "head")
        row = (await connection.execute(text("SELECT cost_usd, is_estimate FROM usage_logs"))).one()
        await transaction.rollback()

    assert tuple(row) == (Decimal("0.0000038"), False)


# --- the limit for all users together ---


async def test_all_callers_together_stop_at_the_total_limit(
    sessions: Sessions, user_id: UUID, read_logs: ReadLogs
) -> None:
    other_id = await add_user(sessions, "b@example.com")
    provider = FakeOpenAI().provider()
    guard = CostGuard(sessions, PLENTY, RESERVED.cost * 2)

    await guard.reserve(provider, RESERVED, operation="chat", user_id=user_id)
    await guard.reserve(provider, RESERVED, operation="evals", user_id=None)  # counts as well

    for who in (other_id, user_id, None):  # nobody has spent as much as one user may
        with pytest.raises(TotalLimitError) as refused:
            await guard.reserve(provider, RESERVED, operation="chat", user_id=who)
        assert (refused.value.status_code, refused.value.code) == (429, "service_limit_reached")
        assert "This server has reached its limit for today" in refused.value.message
        assert refused.value.headers is not None
        assert int(refused.value.headers["Retry-After"]) > 0
    assert len(await read_rows(sessions)) == 2  # a refused call leaves no row
    last = read_logs()[-1]
    assert (last["event"], last["user_id"]) == ("total_limit_reached", None)


async def test_exactly_the_total_limit_is_allowed(sessions: Sessions, user_id: UUID) -> None:
    provider = FakeOpenAI().provider()
    guard = CostGuard(sessions, PLENTY, RESERVED.cost)

    await guard.reserve(provider, RESERVED, operation="chat", user_id=user_id)
    with pytest.raises(TotalLimitError):
        await guard.reserve(provider, RESERVED, operation="chat", user_id=user_id)


async def test_user_who_reached_the_own_limit_is_told_so_and_not_about_the_server(
    sessions: Sessions, user_id: UUID
) -> None:
    provider = FakeOpenAI().provider()
    guard = CostGuard(sessions, RESERVED.cost, RESERVED.cost * 10)
    await guard.reserve(provider, RESERVED, operation="chat", user_id=user_id)

    with pytest.raises(DailyLimitError) as refused:
        await guard.reserve(provider, RESERVED, operation="chat", user_id=user_id)

    assert type(refused.value) is DailyLimitError
    assert refused.value.code == "daily_limit_reached"


async def test_simultaneous_calls_of_many_users_and_two_processes_cannot_exceed_the_total(
    engine: AsyncEngine, sessions: Sessions
) -> None:
    """The API and the worker each have a guard of their own. PostgreSQL is what they share."""
    users = [await add_user(sessions, f"user{number}@example.com") for number in range(10)]
    openai = FakeOpenAI(*[answer(usage=SMALL_USAGE) for _ in range(20)])
    openai.may_answer.clear()
    tracer = LLMTracer(None, capture_content=False)
    total = RESERVED.cost * 3
    api = LLMService(openai.provider(), tracer, CostGuard(sessions, PLENTY, total))
    worker = LLMService(openai.provider(), tracer, CostGuard(sessions, PLENTY, total))

    calls = [
        asyncio.create_task(service.complete(MESSAGES, operation="chat", user_id=user))
        for user in users
        for service in (api, worker)
    ]
    async with asyncio.timeout(20):
        for finished in islice(asyncio.as_completed(calls), 17):
            with pytest.raises(TotalLimitError):
                await finished
        for _ in range(3):
            await openai.arrived.acquire()

    assert len(openai.requests) == 3
    rows = await read_rows(sessions)
    assert sum(row.cost_usd for row in rows) == total  # reserved, and never a cent more
    # Nothing in the database is held while the model is working.
    assert isinstance(engine.pool, AsyncAdaptedQueuePool)
    assert engine.pool.checkedout() == 0

    openai.may_answer.set()
    await asyncio.wait(calls)
    assert [row.is_estimate for row in await read_rows(sessions)] == [False] * 3


async def test_money_that_a_finished_call_did_not_use_is_free_for_the_next_one(
    sessions: Sessions, user_id: UUID
) -> None:
    """A reservation is the highest possible cost. The real cost is far below it."""
    # Room for one reservation, and for what two finished calls really cost.
    guard = CostGuard(sessions, PLENTY, RESERVED.cost + SMALL_COST * 2)
    tracer = LLMTracer(None, capture_content=False)

    async def ask() -> None:
        openai = FakeOpenAI(answer(usage=SMALL_USAGE))
        await LLMService(openai.provider(), tracer, guard).complete(
            MESSAGES, operation="chat", user_id=user_id
        )

    for _ in range(3):  # each reserves the highest cost, and gives almost all of it back
        await ask()
    with pytest.raises(TotalLimitError):  # three real costs leave no room for a fourth
        await ask()

    assert sum(row.cost_usd for row in await read_rows(sessions)) == SMALL_COST * 3


async def test_total_limit_counts_only_today(sessions: Sessions, user_id: UUID) -> None:
    midnight = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    provider = FakeOpenAI().provider()
    guard = CostGuard(sessions, PLENTY, RESERVED.cost)
    await guard.reserve(provider, RESERVED, operation="chat", user_id=user_id)

    async with sessions() as session:
        await session.execute(
            text("UPDATE usage_logs SET created_at = :when"),
            {"when": midnight - timedelta(seconds=1)},
        )
        await session.commit()

    await guard.reserve(provider, RESERVED, operation="chat", user_id=user_id)


async def test_without_a_total_limit_only_the_limit_of_each_user_counts(
    sessions: Sessions, user_id: UUID
) -> None:
    other_id = await add_user(sessions, "b@example.com")
    provider = FakeOpenAI().provider()
    guard = CostGuard(sessions, RESERVED.cost)

    await guard.reserve(provider, RESERVED, operation="chat", user_id=user_id)
    await guard.reserve(provider, RESERVED, operation="chat", user_id=other_id)

    assert len(await read_rows(sessions)) == 2


async def test_work_of_several_calls_is_refused_early_if_the_server_has_no_room(
    sessions: Sessions, user_id: UUID
) -> None:
    provider = FakeOpenAI().provider()
    guard = CostGuard(sessions, PLENTY, RESERVED.cost * 2)

    await guard.check_total(user_id, RESERVED.cost * 2)  # fits exactly
    with pytest.raises(TooExpensiveError) as never:
        await guard.check_total(user_id, RESERVED.cost * 3)
    assert never.value.possible_tomorrow is False

    reservation = await guard.reserve(provider, RESERVED, operation="chat", user_id=None)
    await guard.check_total(user_id, RESERVED.cost * 2)  # a reservation is not counted here
    await guard.settle(reservation, RESERVED, 1, is_estimate=False)
    with pytest.raises(TooExpensiveError) as today:
        await guard.check_total(user_id, RESERVED.cost * 2)
    assert today.value.possible_tomorrow is True


async def test_server_at_its_limit_answers_a_clear_429(sessions: Sessions, user_id: UUID) -> None:
    tracer = LLMTracer(None, capture_content=False)
    guard = CostGuard(sessions, PLENTY, Decimal("0.00000001"))
    service = LLMService(FakeOpenAI().provider(), tracer, guard)
    app: FastAPI = create_app()

    @app.get("/ask")
    async def ask() -> str:
        return (await service.complete(MESSAGES, operation="chat", user_id=user_id)).text

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/ask")

    assert response.status_code == 429
    assert response.json()["code"] == "service_limit_reached"
    assert int(response.headers["Retry-After"]) > 0
