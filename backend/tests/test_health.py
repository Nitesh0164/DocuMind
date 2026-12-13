"""Tests for the health check. Fakes stand in for PostgreSQL and Redis."""

import asyncio

import pytest
from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncEngine

from app.api.dependencies import get_health_service
from app.main import create_app
from app.services.health import HealthService
from tests.conftest import ReadLogs


class FakeProbe:
    """Answers at once, fails, or hangs, depending on the test."""

    def __init__(self, database: str = "ok", redis: str = "ok") -> None:
        self._database = database
        self._redis = redis

    async def ping_database(self) -> None:
        await self._behave(self._database)

    async def ping_redis(self) -> None:
        await self._behave(self._redis)

    async def _behave(self, mode: str) -> None:
        if mode == "fails":
            raise ConnectionError("cannot reach 10.0.0.7")
        if mode == "hangs":
            await asyncio.sleep(60)


@pytest.mark.parametrize(
    ("probe", "status_code", "expected"),
    [
        (FakeProbe(), 200, ("ok", "ok", "ok")),
        (FakeProbe(database="fails"), 503, ("unavailable", "unavailable", "ok")),
        (FakeProbe(redis="fails"), 503, ("unavailable", "ok", "unavailable")),
        (FakeProbe(database="hangs"), 503, ("unavailable", "unavailable", "ok")),
        (
            FakeProbe(database="hangs", redis="hangs"),
            503,
            ("unavailable", "unavailable", "unavailable"),
        ),
    ],
)
async def test_health_reports_each_part(
    probe: FakeProbe, status_code: int, expected: tuple[str, str, str]
) -> None:
    app = create_app()
    app.dependency_overrides[get_health_service] = lambda: HealthService(
        probe, timeout_seconds=0.05
    )

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/v1/health")

    overall, database, redis = expected
    assert response.status_code == status_code
    assert response.json() == {
        "status": overall,
        "checks": {"database": database, "redis": redis},
    }
    assert "X-Request-ID" in response.headers


async def test_failure_reason_is_logged(read_logs: ReadLogs) -> None:
    await HealthService(FakeProbe(redis="fails")).check()

    [line] = read_logs()
    assert line["event"] == "health_check_failed"
    assert line["check"] == "redis"
    assert "cannot reach 10.0.0.7" in line["error"]


async def test_checks_run_at_the_same_time() -> None:
    service = HealthService(FakeProbe(database="hangs", redis="hangs"), timeout_seconds=0.2)

    async with asyncio.timeout(0.35):  # one after the other would need 0.4 s
        await service.check()


async def test_lifespan_creates_the_clients_without_connecting() -> None:
    app = create_app()

    # The addresses in conftest.py do not exist, so connecting here would fail.
    async with app.router.lifespan_context(app):
        assert isinstance(app.state.engine, AsyncEngine)
        assert isinstance(app.state.redis, Redis)
