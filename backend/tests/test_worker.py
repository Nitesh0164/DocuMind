"""Unit tests for the worker. They need no Redis."""

from app.worker import WorkerSettings, ping


async def test_ping_returns_pong() -> None:
    assert await ping({}) == "pong"


def test_ping_is_registered() -> None:
    assert ping in WorkerSettings.functions


def test_worker_uses_redis_address_from_settings() -> None:
    assert WorkerSettings.redis_settings.host == "redis.test"
