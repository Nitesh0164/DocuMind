"""PostgreSQL connection pool."""

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import Settings


def create_engine(settings: Settings) -> AsyncEngine:
    """Create the pool. Nothing connects until the first query."""
    return create_async_engine(
        str(settings.database_url),
        # Test a pooled connection before using it, so a database restart
        # does not break the next request.
        pool_pre_ping=True,
        # Errors would otherwise quote the values of the failed statement, such as a
        # password hash, and end up in the logs.
        hide_parameters=True,
    )


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """Create the function that opens a session for each request."""
    # Keep objects readable after commit(). Reloading them by accident fails in async code.
    return async_sessionmaker(engine, expire_on_commit=False)
