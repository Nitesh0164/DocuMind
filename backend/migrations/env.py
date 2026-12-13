"""Alembic runs this file for every command. It connects Alembic to our app."""

import asyncio

from alembic import context
from sqlalchemy import Connection

from app.core.config import get_settings
from app.core.database import create_engine
from app.core.logging import configure_logging
from app.models import Base


def run_migrations(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=Base.metadata,  # what the database should look like
        compare_server_default=True,
    )
    # One transaction: if a step fails, PostgreSQL undoes the whole migration.
    with context.begin_transaction():
        context.run_migrations()


async def run_on_configured_database() -> None:
    engine = create_engine(get_settings())
    try:
        async with engine.connect() as connection:
            await connection.run_sync(run_migrations)
    finally:
        await engine.dispose()


if context.is_offline_mode():
    raise SystemExit("Offline mode (--sql) is not supported.")

# Tests pass in a connection to the test database. The command line does not, so it
# uses DATABASE_URL.
given_connection: Connection | None = context.config.attributes.get("connection")
if given_connection is None:
    configure_logging(get_settings().log_level)
    asyncio.run(run_on_configured_database())
else:
    run_migrations(given_connection)
