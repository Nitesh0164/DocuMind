"""Unit tests for the worker. They need no Redis."""

from structlog.contextvars import bound_contextvars

from app.core.logging import get_logger
from app.worker import WorkerSettings, bind_job_id, ping
from tests.conftest import ReadLogs


async def test_ping_returns_pong() -> None:
    assert await ping({}) == "pong"


def test_ping_is_registered() -> None:
    assert ping in WorkerSettings.functions


def test_worker_uses_redis_address_from_settings() -> None:
    assert WorkerSettings.redis_settings.host == "redis.test"


async def test_job_id_is_added_to_log_lines(read_logs: ReadLogs) -> None:
    assert WorkerSettings.on_job_start is bind_job_id
    with bound_contextvars():  # restores the context after the test
        await bind_job_id({"job_id": "job-1"})
        get_logger("test").info("working")

    [line] = read_logs()
    assert line["job_id"] == "job-1"
