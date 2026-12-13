"""Migrations work in both directions and create exactly what the models describe."""

from typing import Any

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Connection, inspect, text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.models import Base
from tests.integration.conftest import migrate

pytestmark = pytest.mark.integration

MODEL_TABLES = set(Base.metadata.tables)

SNAPSHOT_QUERIES = {
    "columns": """
        SELECT table_name, column_name, data_type, character_maximum_length,
               numeric_precision, numeric_scale, is_nullable, column_default,
               identity_generation
        FROM information_schema.columns WHERE table_schema = :schema""",
    "constraints": """
        SELECT conrelid::regclass::text, conname, pg_get_constraintdef(oid)
        FROM pg_constraint WHERE connamespace = CAST(:schema AS regnamespace)""",
    "indexes": "SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = :schema",
}


def table_names(connection: Connection) -> set[str]:
    return set(inspect(connection).get_table_names(schema="public")) - {"alembic_version"}


def snapshot(connection: Connection, schema: str) -> dict[str, set[tuple[Any, ...]]]:
    """Describe every column, constraint and index of a schema, without its name."""
    # With an empty search path PostgreSQL writes every name in full: "public.users".
    connection.execute(text("SET LOCAL search_path TO pg_catalog"))
    return {
        kind: {
            tuple(v.replace(f"{schema}.", "") if isinstance(v, str) else v for v in row)
            for row in connection.execute(text(query), {"schema": schema})
            if "alembic_version" not in str(row)
        }
        for kind, query in SNAPSHOT_QUERIES.items()
    }


async def test_downgrade_removes_everything_and_upgrade_restores_it(
    db_engine: AsyncEngine,
) -> None:
    async with db_engine.connect() as connection:
        transaction = await connection.begin()
        before = await connection.run_sync(snapshot, "public")
        await connection.execute(text("SET LOCAL search_path TO public"))

        await connection.run_sync(migrate, "base")
        assert await connection.run_sync(table_names) == set()

        await connection.run_sync(migrate, "head")
        assert await connection.run_sync(table_names) == MODEL_TABLES
        assert await connection.run_sync(snapshot, "public") == before
        await transaction.rollback()


async def test_alembic_finds_nothing_to_change(db_engine: AsyncEngine) -> None:
    """If this fails, a model changed. Run `make migration name=...`."""

    def differences(connection: Connection) -> list[Any]:
        context = MigrationContext.configure(connection, opts={"compare_server_default": True})
        return list(compare_metadata(context, Base.metadata))

    async with db_engine.connect() as connection:
        assert await connection.run_sync(differences) == []


async def test_migrated_tables_equal_the_models_exactly(db_engine: AsyncEngine) -> None:
    """Stricter than Alembic: also compares the text of every CHECK rule.

    Creates the tables a second time, directly from the models, in a temporary schema
    (a folder for tables), and compares both.
    """
    async with db_engine.connect() as connection:
        transaction = await connection.begin()
        await connection.execute(text("CREATE SCHEMA from_models"))
        await connection.execute(text("SET LOCAL search_path TO from_models"))
        await connection.run_sync(Base.metadata.create_all, checkfirst=False)

        expected = await connection.run_sync(snapshot, "from_models")
        actual = await connection.run_sync(snapshot, "public")
        await transaction.rollback()

    assert {name for name, *_ in expected["columns"]} == MODEL_TABLES
    assert actual == expected
