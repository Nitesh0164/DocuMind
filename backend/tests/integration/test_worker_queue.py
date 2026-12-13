"""End-to-end queue check. Needs the Docker stack: `make up`, then `make test-integration`."""

import pytest
from arq import create_pool
from arq.connections import RedisSettings
from arq.jobs import JobStatus

from tests.integration.conftest import REDIS_URL


@pytest.mark.integration
async def test_ping_job_travels_through_redis_and_returns_pong() -> None:
    pool = await create_pool(RedisSettings.from_dsn(REDIS_URL))
    try:
        job = await pool.enqueue_job("ping")
        assert job is not None

        # This process never runs the job. Only the worker container can answer.
        assert await job.result(timeout=15) == "pong"
        assert await job.status() == JobStatus.complete
    finally:
        await pool.aclose()
