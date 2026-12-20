"""Unit tests for queueing jobs. They need no Redis."""

import asyncio
from uuid import uuid4

import pytest
from arq.connections import ArqRedis
from redis.exceptions import ConnectionError as RedisConnectionError

from app.services.job_queue import CLEAN_JOB, INGEST_JOB, JobQueue
from tests.conftest import ReadLogs

OWNER, DOCUMENT = uuid4(), uuid4()


async def test_upload_does_not_fail_without_redis(read_logs: ReadLogs) -> None:
    class BrokenRedis(ArqRedis):
        async def enqueue_job(self, *args: object, **kwargs: object) -> None:
            raise RedisConnectionError("redis://user:secret@host")

    await JobQueue(BrokenRedis()).ingest(OWNER, DOCUMENT)

    [line] = read_logs()
    assert line["event"] == "job_not_queued"
    assert "secret" not in str(line)


async def test_upload_does_not_wait_long_for_redis(monkeypatch: pytest.MonkeyPatch) -> None:
    class HangingRedis(ArqRedis):
        async def enqueue_job(self, *args: object, **kwargs: object) -> None:
            await asyncio.sleep(60)

    monkeypatch.setattr("app.services.job_queue._TIMEOUT_SECONDS", 0.05)
    async with asyncio.timeout(2):
        await JobQueue(HangingRedis()).ingest(OWNER, DOCUMENT)


class RecordingRedis(ArqRedis):
    def __init__(self) -> None:
        self.jobs: list[tuple[tuple[object, ...], dict[str, object]]] = []

    async def enqueue_job(self, *args: object, **kwargs: object) -> None:
        self.jobs.append((args, kwargs))


async def test_same_document_gets_the_same_job_id_so_it_is_queued_once() -> None:
    redis = RecordingRedis()
    queue = JobQueue(redis)

    await queue.ingest(OWNER, DOCUMENT)
    await queue.clean(DOCUMENT)
    await queue.clean(DOCUMENT)

    assert redis.jobs == [
        (
            (INGEST_JOB, str(OWNER), str(DOCUMENT)),
            {"request_id": None, "_job_id": f"ingest:{DOCUMENT}"},
        ),
        ((CLEAN_JOB, str(DOCUMENT)), {"request_id": None, "_job_id": f"cleanup:{DOCUMENT}"}),
        ((CLEAN_JOB, str(DOCUMENT)), {"request_id": None, "_job_id": f"cleanup:{DOCUMENT}"}),
    ]


async def test_deletion_does_not_fail_without_redis(read_logs: ReadLogs) -> None:
    class BrokenRedis(ArqRedis):
        async def enqueue_job(self, *args: object, **kwargs: object) -> None:
            raise RedisConnectionError("redis://user:secret@host")

    await JobQueue(BrokenRedis()).clean(DOCUMENT)

    [line] = read_logs()
    assert (line["event"], line["job"]) == ("job_not_queued", CLEAN_JOB)
    assert line["document_id"] == str(DOCUMENT)
    assert "secret" not in str(line)
