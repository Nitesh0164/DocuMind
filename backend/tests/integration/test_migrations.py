"""Migrations work in both directions and create exactly what the models describe."""

from typing import Any

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Connection, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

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


async def test_names_are_added_without_touching_accounts_and_documents(
    db_engine: AsyncEngine,
) -> None:
    """Starts with the database as it was before, and an account in it that has a document."""
    rows = "SELECT to_jsonb(t) - 'full_name' FROM {} t"
    async with db_engine.connect() as connection:
        transaction = await connection.begin()
        await connection.run_sync(migrate, "c4e8a15f7b26")
        await connection.execute(
            text(
                """
                INSERT INTO users (id, email, password_hash)
                VALUES ('00000000-0000-0000-0000-000000000001', 'old@example.com', 'hash');
                """
            )
        )
        await connection.execute(
            text(
                """
                INSERT INTO documents (id, owner_id, filename, type, size_bytes, file_hash,
                                       storage_key)
                VALUES ('00000000-0000-0000-0000-000000000002',
                        '00000000-0000-0000-0000-000000000001', 'old.pdf', 'pdf', 1,
                        repeat('a', 64), 'key')
                """
            )
        )

        async def read() -> list[Any]:
            return [
                (await connection.scalars(text(rows.format(table)))).all()
                for table in ("users", "documents")
            ]

        before = await read()
        assert [len(table) for table in before] == [1, 1]

        await connection.run_sync(migrate, "head")
        assert await read() == before
        assert (await connection.scalars(text("SELECT full_name FROM users"))).all() == [None]

        await connection.run_sync(migrate, "c4e8a15f7b26")
        assert await read() == before
        await transaction.rollback()


async def test_database_refuses_an_empty_name(db_engine: AsyncEngine) -> None:
    async with db_engine.connect() as connection:
        with pytest.raises(IntegrityError, match="ck_users_full_name_not_empty"):
            await connection.execute(
                text(
                    "INSERT INTO users (id, email, password_hash, full_name)"
                    " VALUES (gen_random_uuid(), 'a@example.com', 'x', '')"
                )
            )


OLD_MESSAGE = """
    INSERT INTO messages (id, session_id, role, content, sources, model)
    VALUES (gen_random_uuid(), '00000000-0000-0000-0000-000000000002', :role, :content,
            CAST(:sources AS jsonb), :model)"""


async def add_conversation(connection: AsyncConnection) -> None:
    await connection.execute(
        text(
            "INSERT INTO users (id, email, password_hash)"
            " VALUES ('00000000-0000-0000-0000-000000000001', 'old@example.com', 'hash')"
        )
    )
    await connection.execute(
        text(
            "INSERT INTO chat_sessions (id, user_id, title)"
            " VALUES ('00000000-0000-0000-0000-000000000002',"
            " '00000000-0000-0000-0000-000000000001', 'An old question')"
        )
    )


async def test_steps_are_added_without_touching_old_conversations(db_engine: AsyncEngine) -> None:
    """Starts with the database as it was before, and a conversation in it."""
    # "head" is later than this step now, so the column of the next one is left out too.
    rows = "SELECT to_jsonb(t) - 'steps' - 'text_removed' FROM {} t ORDER BY 1"
    steps = "SELECT steps FROM messages ORDER BY sequence"
    async with db_engine.connect() as connection:
        transaction = await connection.begin()
        await connection.run_sync(migrate, "5d2f8b61c3ea")
        await add_conversation(connection)
        question = {"role": "user", "content": "How long?", "sources": "[]", "model": None}
        source = '[{"number": 1, "filename": "old.pdf", "page": 4}]'
        answer = {"role": "assistant", "content": "Long [1].", "sources": source, "model": "m"}
        await connection.execute(text(OLD_MESSAGE), [question, answer])

        async def read() -> list[Any]:
            return [
                (await connection.scalars(text(rows.format(table)))).all()
                for table in ("users", "chat_sessions", "messages")
            ]

        before = await read()
        assert [len(table) for table in before] == [1, 1, 2]

        await connection.run_sync(migrate, "head")
        assert await read() == before
        assert (await connection.scalars(text(steps))).all() == [None, None]
        # Code from before the migration does not name the column. It still works.
        await connection.execute(text(OLD_MESSAGE), [question | {"content": "And now?"}])
        assert (await connection.scalars(text(steps))).all() == [None, None, None]
        await connection.execute(
            text("""UPDATE messages SET steps = '[{"tool": "x"}]' WHERE role = 'assistant'""")
        )

        await connection.run_sync(migrate, "5d2f8b61c3ea")
        after = await read()
        assert after[:2] == before[:2]
        assert len(after[2]) == 3
        assert all(row in after[2] for row in before[2])  # the answer lost only its steps
        await transaction.rollback()


@pytest.mark.parametrize("steps", ["null", "{}", '"text"', "1"])
async def test_database_refuses_steps_that_are_not_a_list(
    db_engine: AsyncEngine, steps: str
) -> None:
    insert = text(
        "INSERT INTO messages (id, session_id, role, content, steps) VALUES"
        " (gen_random_uuid(), '00000000-0000-0000-0000-000000000002', 'assistant', 'x',"
        " CAST(:steps AS jsonb))"
    )
    async with db_engine.connect() as connection:
        await add_conversation(connection)
        await connection.execute(insert, {"steps": "[]"})
        await connection.execute(insert, {"steps": None})
        with pytest.raises(IntegrityError, match="ck_messages_steps_is_list"):
            await connection.execute(insert, {"steps": steps})


async def test_note_about_removed_text_is_added_without_touching_old_answers(
    db_engine: AsyncEngine,
) -> None:
    """Starts with the database as it was before, and a conversation in it."""
    rows = "SELECT to_jsonb(t) - 'text_removed' FROM {} t ORDER BY 1"
    removed = "SELECT text_removed FROM messages ORDER BY sequence"
    async with db_engine.connect() as connection:
        transaction = await connection.begin()
        await connection.run_sync(migrate, "7c1e94a2b6d3")
        await add_conversation(connection)
        question = {"role": "user", "content": "How long?", "sources": "[]", "model": None}
        source = '[{"number": 1, "filename": "old.pdf", "page": 4}]'
        answer = {"role": "assistant", "content": "Long [1].", "sources": source, "model": "m"}
        await connection.execute(text(OLD_MESSAGE), [question, answer])

        async def read() -> list[Any]:
            return [
                (await connection.scalars(text(rows.format(table)))).all()
                for table in ("users", "chat_sessions", "messages")
            ]

        before = await read()
        assert [len(table) for table in before] == [1, 1, 2]

        await connection.run_sync(migrate, "head")
        assert await read() == before
        # Nobody knows of removed text in an old answer, so it reads as "none".
        assert (await connection.scalars(text(removed))).all() == [False, False]
        # Code from before the migration does not name the column. It still works.
        await connection.execute(text(OLD_MESSAGE), [question | {"content": "And now?"}])
        assert (await connection.scalars(text(removed))).all() == [False, False, False]
        with pytest.raises(IntegrityError, match="text_removed"):
            async with connection.begin_nested():
                await connection.execute(text("UPDATE messages SET text_removed = NULL"))
        await connection.execute(
            text("UPDATE messages SET text_removed = true WHERE role = 'assistant'")
        )

        await connection.run_sync(migrate, "7c1e94a2b6d3")
        after = await read()
        assert after[:2] == before[:2]
        assert len(after[2]) == 3
        assert all(row in after[2] for row in before[2])  # the answer lost only this note
        await transaction.rollback()
