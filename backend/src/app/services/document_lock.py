"""One at a time may write or remove the files and vectors of a document.

The worker that processes a document holds this lock from its first step to its last.
The worker that cleans up after a deleted document needs the same lock. So if the clean-up
gets it, no processing of that document is running: this is known, not guessed from a
clock. And none can begin to write afterwards, because every processing looks for the row
of its document after it has the lock, and that row is gone.

It is an advisory lock of PostgreSQL: it locks no row, only a number that the callers agree
on. It belongs to one database connection. If a worker dies, PostgreSQL closes its
connection and the lock is free again by itself, so nothing can stay locked forever.
"""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.core.logging import get_logger

logger = get_logger(__name__)


_CHECK_SECONDS = 5
# Does this connection have the lock? An advisory lock with two numbers has objsubid 2.
_HELD = text(
    "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND pid = pg_backend_pid()"
    " AND classid = :first AND objid = :second AND objsubid = 2 AND granted"
)


def lock_key(document_id: UUID) -> tuple[int, int]:
    """Two numbers of 31 bits, made from the first 8 bytes of the ID. Never negative.

    PostgreSQL keeps locks with two numbers apart from locks with one, which the cost
    limit uses. If two documents ever get the same key, one waits for the other without
    need, and nothing else happens.
    """
    raw = document_id.bytes
    return int.from_bytes(raw[:4], "big") >> 1, int.from_bytes(raw[4:8], "big") >> 1


class HeldLock:
    """The lock of one document, while we have it."""

    def __init__(self, connection: AsyncConnection, first: int, second: int) -> None:
        self._connection = connection
        self._key = {"first": first, "second": second}
        # A connection can do one thing at a time, and two tasks may ask at once.
        self._one_at_a_time = asyncio.Lock()

    async def still_held(self) -> bool:
        """Ask PostgreSQL if we really still have the lock. Never raises.

        If the connection broke, the lock is gone although nobody released it. Then this
        says False, and the caller must stop writing.
        """
        try:
            async with self._one_at_a_time, asyncio.timeout(_CHECK_SECONDS):
                return bool(await self._connection.scalar(_HELD, self._key))
        except Exception as error:
            logger.warning("document_lock_lost", error_type=type(error).__name__)
            return False


class DocumentLocks:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    @asynccontextmanager
    async def hold(self, document_id: UUID) -> AsyncIterator[HeldLock | None]:
        """Try to take the lock of a document for the length of the block. Never waits.

        Gives None if somebody else has it right now: then do not touch the files and
        vectors of this document.
        """
        first, second = lock_key(document_id)
        # A connection of its own, for the whole block: the lock lives and dies with it.
        async with self._engine.connect() as connection:
            # Without a transaction, which would stay open and idle for minutes.
            await connection.execution_options(isolation_level="AUTOCOMMIT")
            held = bool(await connection.scalar(select(func.pg_try_advisory_lock(first, second))))
            try:
                yield HeldLock(connection, first, second) if held else None
            finally:
                if held:
                    await self._release(connection, first, second)

    async def _release(self, connection: AsyncConnection, first: int, second: int) -> None:
        """The connection must not go back into the pool with the lock. If the lock cannot be
        released in the normal way, the connection is closed for good, which frees it too."""
        try:
            released = await connection.scalar(select(func.pg_advisory_unlock(first, second)))
        except Exception as error:
            # For example: the connection broke. Then the lock is gone already.
            logger.warning("document_lock_not_released", error_type=type(error).__name__)
            released = False
        except BaseException:  # we are cancelled
            await connection.invalidate()
            raise
        if not released:
            await connection.invalidate()
