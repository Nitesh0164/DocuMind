"""Fixtures for tests that need the Docker stack. Start it with `make up`.

The test database is dropped and rebuilt on every run, so two checks come first:
1. The address must be exactly documind_test on 127.0.0.1:5433.
2. The server must report the name that only docker-compose.yml gives it.
Everything a single test writes is undone or deleted when that test ends.
"""

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from uuid import uuid4

import chromadb
import pytest
import pytest_asyncio
from alembic import command
from alembic.config import Config
from sqlalchemy import URL, Connection, delete, make_url, text
from sqlalchemy.ext.asyncio import (
    AsyncConnection,
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

from app.core.database import create_session_factory
from app.models import DocumentDeletion, UsageLog, User

Sessions = async_sessionmaker[AsyncSession]

# The Docker services as seen from the developer's machine. Not "localhost": Windows
# tries IPv6 first and needs 2 s to give up, but arq waits only 1 s per attempt.
REDIS_URL = "redis://127.0.0.1:6379/0"
DEFAULT_TEST_DATABASE_URL = (
    "postgresql+asyncpg://documind:documind@127.0.0.1:5433/documind_test"  # local only
)

# cluster_name in docker-compose.yml
DOCKER_SERVER_NAME = "documind-docker"

ALEMBIC_INI = Path(__file__).resolve().parents[2] / "alembic.ini"


def parse_test_database_url(raw_url: str) -> URL:
    """Refuse everything except the one test database. Only the login may differ."""
    url = make_url(raw_url)
    target = (url.drivername, url.host, url.port, url.database)
    if target != ("postgresql+asyncpg", "127.0.0.1", 5433, "documind_test"):
        # The full address is not shown, because it contains a password.
        raise ValueError(f"Not the test database: {url.host}:{url.port}/{url.database}")
    if url.query:
        raise ValueError("Options are not allowed: ?host=... could lead to another server")
    return url


async def ensure_docker_server(connection: AsyncConnection, expected: str) -> None:
    """Stop unless this is DocuMind's own PostgreSQL container."""
    name = await connection.scalar(text("SHOW cluster_name"))
    if name != expected:
        raise RuntimeError(f'Expected server "{expected}", got "{name}". Run `make up` first.')


def migrate(connection: Connection, revision: str) -> None:
    """Run Alembic on this connection: "head" is the newest version. Others go back."""
    config = Config(ALEMBIC_INI)
    config.attributes["connection"] = connection  # see migrations/env.py
    if revision != "head":
        command.downgrade(config, revision)
    else:
        command.upgrade(config, revision)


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
                bind=connection,
                join_transaction_mode="create_savepoint",
                expire_on_commit=False,  # like create_session_factory in the app
            ) as session:
                yield session
        finally:
            await transaction.rollback()


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def test_database_url() -> URL:
    """Rebuild the test database from the migrations, once per test run."""
    # Read here and not in Settings, because the application must never know it.
    url = parse_test_database_url(os.environ.get("TEST_DATABASE_URL", DEFAULT_TEST_DATABASE_URL))

    # A database cannot drop itself, so connect to the built-in "postgres" one.
    # DROP and CREATE DATABASE do not work in a transaction, hence AUTOCOMMIT.
    admin = create_async_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    try:
        async with admin.connect() as connection:
            await ensure_docker_server(connection, DOCKER_SERVER_NAME)
            # The name is written out, so this can never drop anything else.
            await connection.execute(text("DROP DATABASE IF EXISTS documind_test WITH (FORCE)"))
            await connection.execute(text("CREATE DATABASE documind_test"))
    finally:
        await admin.dispose()

    engine = create_async_engine(url)
    try:
        async with engine.begin() as connection:
            await connection.run_sync(migrate, "head")
    finally:
        await engine.dispose()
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


@pytest.fixture
async def engine(test_database_url: URL) -> AsyncIterator[AsyncEngine]:
    """A pool like the app's, for tests that really commit. Deletes everything at the end."""
    engine = create_async_engine(test_database_url)
    yield engine
    async with engine.begin() as connection:
        await connection.execute(delete(UsageLog))
        await connection.execute(delete(User))
        await connection.execute(delete(DocumentDeletion))  # points to nothing, so it stays
    await engine.dispose()


@pytest.fixture
def sessions(engine: AsyncEngine) -> Sessions:
    return create_session_factory(engine)


@pytest.fixture
async def collection() -> AsyncIterator[Any]:
    """A collection for one test only. The app's own is never touched."""
    client = await chromadb.AsyncHttpClient(host="127.0.0.1", port=8001)
    name = f"test-{uuid4()}"
    yield await client.get_or_create_collection(
        name, embedding_function=None, configuration={"hnsw": {"space": "cosine"}}
    )
    await client.delete_collection(name)
