"""Usage rows in the real test database. OpenAI is still a fake."""

from collections.abc import AsyncIterator
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.database import create_session_factory
from app.llm.base import ChatMessage
from app.llm.tracing import LLMTracer
from app.models import UsageLog, User, UserRole
from app.services.llm import LLMService
from tests.llm_fakes import ANSWER, FakeOpenAI, answer

pytestmark = pytest.mark.integration

MESSAGES = [ChatMessage("user", "Hello")]


@pytest.fixture
async def engine(db_engine: AsyncEngine) -> AsyncIterator[AsyncEngine]:
    """These tests really commit, so the rows are deleted afterwards."""
    yield db_engine
    async with db_engine.begin() as connection:
        await connection.execute(delete(UsageLog))
        await connection.execute(delete(User))


def make_service(engine: AsyncEngine) -> LLMService:
    return LLMService(
        FakeOpenAI(answer()).provider(),
        LLMTracer(None, capture_content=False),
        create_session_factory(engine),
    )


async def test_usage_row_stays_when_the_request_is_rolled_back(engine: AsyncEngine) -> None:
    sessions = create_session_factory(engine)
    async with sessions() as session:
        user = User(email="a@example.com", password_hash="x", role=UserRole.USER)  # noqa: S106
        session.add(user)
        await session.commit()

    async with sessions() as request_session:
        request_session.add(
            User(email="b@example.com", password_hash="x", role=UserRole.USER)  # noqa: S106
        )
        await request_session.flush()
        await make_service(engine).complete(MESSAGES, operation="chat", user_id=user.id)
        await request_session.rollback()  # something else in the request failed

    async with sessions() as session:
        row = (await session.scalars(select(UsageLog))).one()
        assert await session.scalar(select(func.count()).select_from(User)) == 1
    assert row.user_id == user.id
    assert row.cost_usd == Decimal("0.00017")


async def test_answer_is_returned_when_the_database_refuses_the_row(engine: AsyncEngine) -> None:
    result = await make_service(engine).complete(MESSAGES, operation="chat", user_id=uuid4())

    assert result.text == ANSWER
    async with create_session_factory(engine)() as session:
        assert (await session.scalars(select(UsageLog))).all() == []
