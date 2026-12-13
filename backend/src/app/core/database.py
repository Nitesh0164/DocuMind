"""PostgreSQL connection pool."""

from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app.core.config import Settings


def create_engine(settings: Settings) -> AsyncEngine:
    """Create the pool. Nothing connects until the first query."""
    return create_async_engine(
        str(settings.database_url),
        # Test a pooled connection before using it, so a database restart
        # does not break the next request.
        pool_pre_ping=True,
    )
