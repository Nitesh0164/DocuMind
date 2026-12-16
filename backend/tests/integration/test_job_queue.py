"""How arq treats our job IDs, with the real Redis. The work itself is a fake.

Uses database 1 of the Docker Redis. The worker container uses database 0.
"""

import asyncio
from collections.abc import AsyncIterator
from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from arq import func
from arq.connections import ArqRedis
from arq.constants import in_progress_key_prefix, result_key_prefix
from arq.worker import Worker

from app.services.ingestion import RetryLaterError
from app.services.job_queue import INGEST_JOB, JobQueue, job_id_for
from app.worker import WorkerSettings, bind_job_id, ingest_document
from tests.integration.conftest import REDIS_URL

pytestmark = pytest.mark.integration

OWNER, DOCUMENT = uuid4(), uuid4()
JOB_ID = job_id_for(DOCUMENT)


class FakeIngestion:
    def __init__(self) -> None:
        self.runs = 0
        self.errors: list[Exception] = []

    async def ingest(self, owner_id: UUID, document_id: UUID) -> None:
        assert (owner_id, document_id) == (OWNER, DOCUMENT)
        self.runs += 1
        if self.errors:
            raise self.errors.pop(0)


@pytest.fixture
async def redis() -> AsyncIterator[ArqRedis]:
    redis: ArqRedis = ArqRedis.from_url(REDIS_URL.removesuffix("/0") + "/1")
    await redis.flushdb()
    yield redis
    await redis.flushdb()
    await redis.aclose()


@pytest.fixture
def ingestion() -> FakeIngestion:
    return FakeIngestion()


async def work(redis: ArqRedis, ingestion: FakeIngestion, **changes: Any) -> None:  # noqa: ANN401
    """Run the worker with its real settings until nothing is waiting."""
    options: dict[str, Any] = {"keep_result": WorkerSettings.keep_result} | changes
    worker = Worker(
        [job for job in WorkerSettings.functions if job.name == INGEST_JOB],
        redis_pool=redis,
        ctx={"ingestion": ingestion},
        on_job_start=bind_job_id,
        burst=True,
        poll_delay=0.02,
        handle_signals=False,
        **options,
    )
    async with asyncio.timeout(20):
        await worker.async_run()


async def count_waiting(redis: ArqRedis) -> int:
    return int(await redis.zcard(redis.default_queue_name))


async def test_document_is_queued_once_and_can_be_queued_again_afterwards(
    redis: ArqRedis, ingestion: FakeIngestion
) -> None:
    queue = JobQueue(redis)
    for expected_runs in (1, 2, 3):
        await asyncio.gather(*[queue.ingest(OWNER, DOCUMENT) for _ in range(5)])
        assert await count_waiting(redis) == 1

        await work(redis, ingestion)

        assert ingestion.runs == expected_runs
        assert await redis.keys(f"*{JOB_ID}*") == []  # nothing left that could block the ID


async def test_same_is_true_after_an_unexpected_error(
    redis: ArqRedis, ingestion: FakeIngestion
) -> None:
    ingestion.errors = [RuntimeError("bug")]
    for expected_runs in (1, 2):
        await JobQueue(redis).ingest(OWNER, DOCUMENT)
        await work(redis, ingestion)
        assert ingestion.runs == expected_runs


async def test_a_kept_result_would_block_the_id_until_it_expires(
    redis: ArqRedis, ingestion: FakeIngestion
) -> None:
    """This is arq's normal behaviour, and why WorkerSettings.keep_result is 0."""
    queue = JobQueue(redis)
    await queue.ingest(OWNER, DOCUMENT)
    await work(redis, ingestion, keep_result=1)
    assert await redis.exists(result_key_prefix + JOB_ID)

    await queue.ingest(OWNER, DOCUMENT)
    assert await count_waiting(redis) == 0  # refused

    await asyncio.sleep(1.1)
    await queue.ingest(OWNER, DOCUMENT)
    assert await count_waiting(redis) == 1


async def test_waiting_retry_is_not_queued_a_second_time(
    redis: ArqRedis, ingestion: FakeIngestion
) -> None:
    queue = JobQueue(redis)
    ingestion.errors = [RetryLaterError(timedelta(seconds=0.5))]
    await queue.ingest(OWNER, DOCUMENT)
    await work(redis, ingestion, max_burst_jobs=1)
    assert ingestion.runs == 1
    assert await count_waiting(redis) == 1

    await queue.ingest(OWNER, DOCUMENT)  # the check that runs every minute does this
    assert await count_waiting(redis) == 1
    await work(redis, ingestion)

    assert ingestion.runs == 2


async def test_job_that_expired_while_the_worker_was_down_can_be_queued_again(
    redis: ArqRedis, ingestion: FakeIngestion
) -> None:
    """arq forgets the details of a job after 24 hours, but keeps its ID in the queue."""
    await redis.enqueue_job(
        INGEST_JOB, str(OWNER), str(DOCUMENT), _job_id=JOB_ID, _expires=timedelta(milliseconds=20)
    )
    await asyncio.sleep(0.1)
    await work(redis, ingestion)
    assert ingestion.runs == 0
    assert await redis.keys(f"*{JOB_ID}*") == []

    await JobQueue(redis).ingest(OWNER, DOCUMENT)
    await work(redis, ingestion)
    assert ingestion.runs == 1


async def test_job_of_a_killed_worker_runs_again(redis: ArqRedis, ingestion: FakeIngestion) -> None:
    """A killed worker leaves the job in the queue, marked as running for a while."""
    await JobQueue(redis).ingest(OWNER, DOCUMENT)
    await redis.psetex(in_progress_key_prefix + JOB_ID, 600, b"1")

    worker = asyncio.create_task(work(redis, ingestion))
    await asyncio.sleep(0.3)
    assert ingestion.runs == 0  # still marked
    await worker

    assert ingestion.runs == 1


async def test_job_survives_a_worker_that_is_stopped_while_it_runs(redis: ArqRedis) -> None:
    started = asyncio.Event()

    class SlowIngestion(FakeIngestion):
        async def ingest(self, owner_id: UUID, document_id: UUID) -> None:
            await super().ingest(owner_id, document_id)
            if self.runs == 1:
                started.set()
                await asyncio.sleep(60)

    ingestion = SlowIngestion()
    await JobQueue(redis).ingest(OWNER, DOCUMENT)
    worker = Worker(
        [func(ingest_document, name=INGEST_JOB)],
        redis_pool=redis,
        ctx={"ingestion": ingestion},
        keep_result=0,
        poll_delay=0.02,
        handle_signals=False,
    )
    running = asyncio.create_task(worker.async_run())
    await started.wait()
    for task in worker.tasks.values():  # what arq does after SIGTERM
        task.cancel()
    running.cancel()
    await asyncio.gather(running, *worker.tasks.values(), return_exceptions=True)
    assert await count_waiting(redis) == 1
    await redis.delete(in_progress_key_prefix + JOB_ID)

    await work(redis, ingestion)
    assert ingestion.runs == 2
