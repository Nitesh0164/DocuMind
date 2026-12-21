"""Unit tests for the worker. They need no Redis."""

from datetime import timedelta
from uuid import UUID, uuid4

import pytest
from arq import Retry
from structlog.contextvars import bound_contextvars

from app.core.logging import get_logger
from app.ingestion.limits import PdfLimits
from app.services.document_cleanup import (
    ATTEMPT_DURATION,
    CONFIRM_DELAY,
    LEASE,
    DocumentCleanupService,
)
from app.services.ingestion import (
    CLAIM_DURATION,
    JOB_DURATION,
    MAX_ATTEMPTS,
    RETRY_DELAYS,
    IngestionService,
    RetryLaterError,
)
from app.services.job_queue import CLEAN_JOB, INGEST_JOB, JobQueue
from app.vectorstore import chroma
from app.worker import (
    WorkerSettings,
    bind_job_id,
    clean_deleted_document,
    ingest_document,
    ping,
    queue_cleanups,
    remove_ended_visits,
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
    assert jobs[CLEAN_JOB].coroutine is clean_deleted_document
    assert [job.coroutine for job in WorkerSettings.cron_jobs] == [
        requeue_waiting,
        queue_cleanups,
        remove_ended_visits,
    ]
    # All look right after a restart too. The first two then look every minute.
    assert all(job.run_at_startup for job in WorkerSettings.cron_jobs)


def test_times_fit_into_each_other() -> None:
    """The job ends itself first, then arq would, and only then others may take over."""
    timeout = next(j.timeout_s for j in WorkerSettings.functions if j.name == INGEST_JOB)
    assert timeout is not None

    assert PdfLimits(1).seconds < JOB_DURATION.total_seconds()
    assert JOB_DURATION.total_seconds() < timeout < CLAIM_DURATION.total_seconds()
    assert len(RETRY_DELAYS) == MAX_ATTEMPTS - 1


def test_times_of_a_cleanup_fit_into_each_other() -> None:
    """The attempt ends itself first, then arq would, and only then others may take over."""
    job = next(j for j in WorkerSettings.functions if j.name == CLEAN_JOB)
    assert job.timeout_s is not None

    assert ATTEMPT_DURATION.total_seconds() < job.timeout_s < LEASE.total_seconds()
    # PostgreSQL decides when a clean-up is tried again. arq must not do it as well.
    assert job.max_tries == 1
    # The second look comes later than any single write to ChromaDB can take.
    assert CONFIRM_DELAY.total_seconds() > chroma._TIMEOUT_SECONDS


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


class FakeCleanup:
    def __init__(self) -> None:
        self.cleaned: list[UUID] = []
        self.queues: list[JobQueue] = []

    async def clean(self, document_id: UUID) -> None:
        self.cleaned.append(document_id)
        get_logger("test").info("working")

    async def queue_due(self, queue: JobQueue) -> None:
        self.queues.append(queue)


async def test_cleanup_job_passes_the_id_on_and_names_it_in_the_log(read_logs: ReadLogs) -> None:
    document_id = uuid4()
    cleanup = FakeCleanup()

    with bound_contextvars():
        await clean_deleted_document({"cleanup": cleanup}, str(document_id), request_id="request-1")

    assert cleanup.cleaned == [document_id]
    [line] = read_logs()
    assert line["document_id"] == str(document_id)
    assert line["request_id"] == "request-1"


async def test_worker_looks_for_cleanups_that_are_due() -> None:
    cleanup = FakeCleanup()

    await queue_cleanups({"cleanup": cleanup, "redis": object()})

    assert len(cleanup.queues) == 1


async def test_retry_is_passed_to_arq() -> None:
    ingestion = FakeIngestion(RetryLaterError(timedelta(seconds=30)))

    with bound_contextvars(), pytest.raises(Retry) as raised:
        await ingest_document({"ingestion": ingestion}, str(uuid4()), str(uuid4()))

    assert raised.value.defer_score == 30_000


async def test_worker_starts_and_stops_without_any_service() -> None:
    ctx: dict[str, object] = {}

    await start(ctx)
    ingestion, cleanup = ctx["ingestion"], ctx["cleanup"]
    assert isinstance(ingestion, IngestionService)
    assert isinstance(cleanup, DocumentCleanupService)
    # The processing holds the lock of its document, and the clean-up asks the same locks.
    assert ingestion._locks is not None
    assert ingestion._locks is cleanup._locks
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


class FakeVisitorChats:
    def __init__(self) -> None:
        self.lifetimes: list[timedelta] = []

    async def remove_ended(self, token_lifetime: timedelta) -> int:
        self.lifetimes.append(token_lifetime)
        return 0


async def test_worker_removes_demo_chats_once_no_token_of_their_login_can_work() -> None:
    chats = FakeVisitorChats()

    await remove_ended_visits({"visitor_chats": chats})

    # A refresh token works for 7 days, and the last access token it gave for 15 minutes.
    assert chats.lifetimes == [timedelta(days=7, minutes=15)]
