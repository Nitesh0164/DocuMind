"""Fixtures for tests that need the Docker stack. Start it with `make up`.

Database tests never touch development data. They use a second database, whose name
must end in "_test", and everything a test writes is undone when the test ends.
"""

import os
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import pytest
import pytest_asyncio
from sqlalchemy import URL, make_url, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

# The Docker services as seen from the developer's machine. Not "localhost": Windows
# tries IPv6 first and needs 2 s to give up, but arq waits only 1 s per attempt.
REDIS_URL = "redis://127.0.0.1:6379/0"
DEFAULT_TEST_DATABASE_URL = (
    "postgresql+asyncpg://documind:documind@127.0.0.1:5433/documind_test"  # local only
)


def parse_test_database_url(raw_url: str) -> URL:
    """Refuse any database that is not clearly meant for tests."""
    url = make_url(raw_url)
    if not re.fullmatch(r"[a-z0-9_]+_test", url.database or ""):
        raise ValueError(f'Test database name must end in "_test", got "{url.database}"')
    return url


@asynccontextmanager
async def rolled_back_session(engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    """Open a session whose changes are always undone, even after a commit().

    The outer transaction belongs to this function and is never committed. Inside it,
    "create_savepoint" turns each commit() of the tested code into a savepoint, which
    is a bookmark within the outer transaction.
    """
    async with engine.connect() as connection:
        transaction = await connection.begin()
        try:
            async with AsyncSession(
                bind=connection, join_transaction_mode="create_savepoint"
            ) as session:
                yield session
        finally:
            await transaction.rollback()


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def test_database_url() -> URL:
    """Create the test database if it is missing, once per test run."""
    # Read here and not in Settings, because the application must never know it.
    url = parse_test_database_url(os.environ.get("TEST_DATABASE_URL", DEFAULT_TEST_DATABASE_URL))

    # A database cannot create itself, so connect to the built-in "postgres" one.
    # CREATE DATABASE is not allowed inside a transaction, hence AUTOCOMMIT.
    admin = create_async_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    try:
        async with admin.connect() as connection:
            exists = await connection.scalar(
                text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": url.database}
            )
            if not exists:
                # Safe to insert: parse_test_database_url allows only a-z, 0-9 and _.
                await connection.execute(text(f'CREATE DATABASE "{url.database}"'))
    finally:
        await admin.dispose()
    return url


@pytest.fixture
async def db_engine(test_database_url: URL) -> AsyncIterator[AsyncEngine]:
    """An engine for one test.

    NullPool closes connections at once. A connection belongs to the event loop that
    opened it, and each test has its own loop, so connections cannot be shared.
    """
    engine = create_async_engine(test_database_url, poolclass=NullPool)
    yield engine
    await engine.dispose()


@pytest.fixture
async def db_session(db_engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    """A database session for one test. Repository tests should ask for this."""
    async with rolled_back_session(db_engine) as session:
        yield session
