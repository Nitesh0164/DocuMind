"""End-to-end queue check. Needs the Docker stack: `make up`, then `make test-integration`."""

import pytest
from arq import create_pool
from arq.connections import RedisSettings
from arq.jobs import JobStatus

# The Docker Redis as seen from the developer's machine. Not "localhost": Windows tries
# IPv6 first and needs 2 s to give up, but arq waits only 1 s per attempt.
REDIS_DSN = "redis://127.0.0.1:6379/0"


@pytest.mark.integration
async def test_ping_job_travels_through_redis_and_returns_pong() -> None:
    pool = await create_pool(RedisSettings.from_dsn(REDIS_DSN))
    try:
        job = await pool.enqueue_job("ping")
        assert job is not None

        # This process never runs the job. Only the worker container can answer.
        assert await job.result(timeout=15) == "pong"
        assert await job.status() == JobStatus.complete
    finally:
        await pool.aclose()
