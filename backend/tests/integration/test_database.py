"""Proves that the test database is separate and that tests leave nothing behind."""

import pytest
from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.main import create_app
from tests.integration.conftest import (
    DOCKER_SERVER_NAME,
    REDIS_URL,
    ensure_docker_server,
    rolled_back_session,
)

pytestmark = pytest.mark.integration


async def test_session_uses_the_test_database(db_session: AsyncSession) -> None:
    name = await db_session.scalar(text("SELECT current_database()"))

    assert name == "documind_test"


async def test_only_our_docker_server_is_accepted(db_engine: AsyncEngine) -> None:
    async with db_engine.connect() as connection:
        await ensure_docker_server(connection, DOCKER_SERVER_NAME)
        with pytest.raises(RuntimeError, match="Expected server"):
            await ensure_docker_server(connection, "another-server")


async def test_changes_are_undone_even_after_a_commit(db_engine: AsyncEngine) -> None:
    async with rolled_back_session(db_engine) as session:
        await session.execute(text("CREATE TABLE probe (note text)"))
        await session.execute(text("INSERT INTO probe VALUES ('hello')"))
        await session.commit()
        # Visible to this test, so it can check its own work.
        assert await session.scalar(text("SELECT note FROM probe")) == "hello"

    async with db_engine.connect() as connection:
        assert await connection.scalar(text("SELECT to_regclass('probe')")) is None


async def test_changes_are_undone_after_a_crash(db_engine: AsyncEngine) -> None:
    with pytest.raises(RuntimeError):
        async with rolled_back_session(db_engine) as session:
            await session.execute(text("CREATE TABLE probe (note text)"))
            await session.commit()
            raise RuntimeError("the test failed here")

    async with db_engine.connect() as connection:
        assert await connection.scalar(text("SELECT to_regclass('probe')")) is None


async def test_health_route_works_with_real_stores(db_engine: AsyncEngine) -> None:
    """Runs route, service and repository in this process, so coverage sees them."""
    app = create_app()
    redis: Redis = Redis.from_url(REDIS_URL)
    app.state.engine, app.state.redis = db_engine, redis
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.get("/api/v1/health")
    finally:
        await redis.aclose()

    assert response.status_code == 200
    assert response.json()["checks"] == {"database": "ok", "redis": "ok"}
