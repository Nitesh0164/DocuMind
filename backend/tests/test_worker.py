"""Unit tests for the worker. They need no Redis."""

from datetime import timedelta
from uuid import UUID, uuid4

import pytest
from arq import Retry
from structlog.contextvars import bound_contextvars

from app.core.logging import get_logger
from app.ingestion.limits import PdfLimits
from app.services.ingestion import (
    CLAIM_DURATION,
    JOB_DURATION,
    MAX_ATTEMPTS,
    RETRY_DELAYS,
    IngestionService,
    RetryLaterError,
)
from app.services.job_queue import INGEST_JOB
from app.worker import (
    WorkerSettings,
    bind_job_id,
    ingest_document,
    ping,
    requeue_waiting,
    start,
    stop,
)
from tests.conftest import ReadLogs


async def test_ping_returns_pong() -> None:
    assert await ping({}) == "pong"


def test_jobs_are_registered() -> None:
    jobs = {job.name: job for job in WorkerSettings.functions}

    assert jobs["ping"].coroutine is ping
    assert jobs[INGEST_JOB].coroutine is ingest_document
    assert [job.coroutine for job in WorkerSettings.cron_jobs] == [requeue_waiting]


def test_times_fit_into_each_other() -> None:
    """The job ends itself first, then arq would, and only then others may take over."""
    timeout = next(j.timeout_s for j in WorkerSettings.functions if j.name == INGEST_JOB)
    assert timeout is not None

    assert PdfLimits(1).seconds < JOB_DURATION.total_seconds()
    assert JOB_DURATION.total_seconds() < timeout < CLAIM_DURATION.total_seconds()
    assert len(RETRY_DELAYS) == MAX_ATTEMPTS - 1


def test_finished_job_leaves_no_result() -> None:
    """With an old result, arq would refuse to queue the same document again."""
    assert WorkerSettings.keep_result == 0
    assert all(j.keep_result_s is None for j in WorkerSettings.functions if j.name != "ping")


class FakeIngestion:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.calls: list[tuple[UUID, UUID]] = []

    async def ingest(self, owner_id: UUID, document_id: UUID) -> None:
        self.calls.append((owner_id, document_id))
        get_logger("test").info("working")
        if self.error:
            raise self.error


async def test_job_passes_the_ids_on_and_names_them_in_the_log(read_logs: ReadLogs) -> None:
    owner_id, document_id = uuid4(), uuid4()
    ingestion = FakeIngestion()

    with bound_contextvars():
        await ingest_document(
            {"ingestion": ingestion}, str(owner_id), str(document_id), request_id="request-1"
        )

    assert ingestion.calls == [(owner_id, document_id)]
    [line] = read_logs()
    assert line["document_id"] == str(document_id)
    assert line["request_id"] == "request-1"


async def test_retry_is_passed_to_arq() -> None:
    ingestion = FakeIngestion(RetryLaterError(timedelta(seconds=30)))

    with bound_contextvars(), pytest.raises(Retry) as raised:
        await ingest_document({"ingestion": ingestion}, str(uuid4()), str(uuid4()))

    assert raised.value.defer_score == 30_000


async def test_worker_starts_and_stops_without_any_service() -> None:
    ctx: dict[str, object] = {}

    await start(ctx)
    assert isinstance(ctx["ingestion"], IngestionService)
    await stop(ctx)


def test_worker_uses_redis_address_from_settings() -> None:
    assert WorkerSettings.redis_settings.host == "redis.test"


async def test_job_id_is_added_to_log_lines(read_logs: ReadLogs) -> None:
    assert WorkerSettings.on_job_start is bind_job_id
    with bound_contextvars():  # restores the context after the test
        await bind_job_id({"job_id": "job-1"})
        get_logger("test").info("working")

    [line] = read_logs()
    assert line["job_id"] == "job-1"
