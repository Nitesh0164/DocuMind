"""The lock of a document, with the real PostgreSQL."""

import asyncio
from uuid import uuid4

import pytest
from sqlalchemy import URL, text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app.services.document_lock import DocumentLocks, lock_key
from tests.conftest import ReadLogs

pytestmark = pytest.mark.integration

# pg_locks shows the locks of every database of the server. Only the test database counts
# here: the worker of the development stack holds locks of its own.
ADVISORY_LOCKS = text(
    "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND objsubid = 2"
    " AND database = (SELECT oid FROM pg_database WHERE datname = current_database())"
)
KILL_HOLDER = text(
    "SELECT pg_terminate_backend(pid) FROM pg_locks WHERE locktype = 'advisory'"
    " AND classid = :first AND objid = :second AND objsubid = 2"
    " AND database = (SELECT oid FROM pg_database WHERE datname = current_database())"
)


async def locks_held(engine: AsyncEngine) -> int:
    """How many document locks anybody holds, as PostgreSQL sees it."""
    async with engine.connect() as connection:
        return int(await connection.scalar(ADVISORY_LOCKS) or 0)


async def test_only_one_holds_the_lock_of_a_document(engine: AsyncEngine) -> None:
    first_worker, second_worker = DocumentLocks(engine), DocumentLocks(engine)
    document, other_document = uuid4(), uuid4()

    async with first_worker.hold(document) as first:
        assert first is not None
        assert await first.still_held()
        async with second_worker.hold(document) as second:
            assert second is None  # and it did not wait
        async with second_worker.hold(other_document) as other:
            assert other is not None
        assert await first.still_held()  # the second one has released nothing of ours

    async with second_worker.hold(document) as second:
        assert second is not None


async def test_lock_is_free_after_an_error(engine: AsyncEngine) -> None:
    locks, document = DocumentLocks(engine), uuid4()

    with pytest.raises(RuntimeError, match="broken"):
        async with locks.hold(document):
            raise RuntimeError("broken")

    assert await locks_held(engine) == 0
    async with locks.hold(document) as lock:
        assert lock is not None


async def test_lock_is_free_after_a_cancellation(engine: AsyncEngine) -> None:
    locks, document = DocumentLocks(engine), uuid4()
    reached = asyncio.Event()

    async def work() -> None:
        async with locks.hold(document):
            reached.set()
            await asyncio.sleep(60)

    task = asyncio.create_task(work())
    await reached.wait()
    assert await locks_held(engine) == 1
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert await locks_held(engine) == 0


async def test_connection_goes_back_into_the_pool_without_the_lock(test_database_url: URL) -> None:
    """A pool gives the same connection to the next caller. The lock must not travel with it."""
    one_connection = create_async_engine(test_database_url, pool_size=1, max_overflow=0)
    try:
        locks, document = DocumentLocks(one_connection), uuid4()
        async with locks.hold(document) as lock:
            assert lock is not None

        assert await locks_held(one_connection) == 0  # asked on that same connection
        async with locks.hold(document) as lock:
            assert lock is not None
    finally:
        await one_connection.dispose()


async def test_lock_dies_with_its_connection_and_the_holder_can_find_out(
    engine: AsyncEngine, read_logs: ReadLogs
) -> None:
    """Like a worker that has lost its connection. Nobody has released the lock."""
    locks, document = DocumentLocks(engine), uuid4()
    first, second = lock_key(document)

    async with locks.hold(document) as lock:
        assert lock is not None
        async with engine.connect() as connection:
            await connection.execute(KILL_HOLDER, {"first": first, "second": second})

        assert not await lock.still_held()
        # Somebody else can have it now. This is why the holder has to ask.
        async with locks.hold(document) as other:
            assert other is not None
    # Leaving the block did not fail, although there was nothing left to release.

    assert await locks_held(engine) == 0
    assert "document_lock_lost" in [line["event"] for line in read_logs()]


async def test_many_tasks_can_ask_at_the_same_time(engine: AsyncEngine) -> None:
    """A connection can only do one thing at a time. The lock puts the questions in a row."""
    async with DocumentLocks(engine).hold(uuid4()) as lock:
        assert lock is not None

        answers = await asyncio.gather(*[lock.still_held() for _ in range(5)])

    assert answers == [True] * 5


def test_key_is_made_of_two_small_numbers_and_is_always_the_same() -> None:
    document = uuid4()

    first, second = lock_key(document)

    assert 0 <= first < 2**31
    assert 0 <= second < 2**31
    assert lock_key(document) == (first, second)
    assert lock_key(uuid4()) != (first, second)
