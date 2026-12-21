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


# The tests of older migrations go on to "head", and compare the rows with what they were.
# A column that a later migration adds did not exist then, so each of them leaves it out
# (- 'google_sub' - 'visitor_id'). All columns that did exist are still compared.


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
    rows = "SELECT to_jsonb(t) - 'full_name' - 'google_sub' - 'visitor_id' FROM {} t"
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
    rows = (
        "SELECT to_jsonb(t) - 'steps' - 'text_removed' - 'google_sub' - 'visitor_id' "
        "FROM {} t ORDER BY 1"
    )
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
    rows = "SELECT to_jsonb(t) - 'text_removed' - 'google_sub' - 'visitor_id' FROM {} t ORDER BY 1"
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


BEFORE_GOOGLE = "2b8d4f6a9c15"
ADMIN = "00000000-0000-0000-0000-00000000000a"
ANNA = "00000000-0000-0000-0000-00000000000b"
GONE = "00000000-0000-0000-0000-00000000000c"
OLD_USER = """
    INSERT INTO users (id, email, password_hash, full_name, role, is_active)
    VALUES (:id, :email, :password_hash, :full_name, :role, :is_active)"""
GOOGLE_USER = """
    INSERT INTO users (id, email, password_hash, google_sub)
    VALUES (gen_random_uuid(), :email, :password_hash, :google_sub)"""


async def add_accounts_with_data(connection: AsyncConnection) -> None:
    """Three accounts as they are today: an admin, a user with data, a closed account."""
    await connection.execute(
        text(OLD_USER),
        [
            {
                "id": ADMIN,
                "email": "admin@example.com",
                "password_hash": "hash-of-the-admin",
                "full_name": "The Admin",
                "role": "admin",
                "is_active": True,
            },
            {
                "id": ANNA,
                "email": "anna@example.com",
                "password_hash": "hash-of-anna",
                "full_name": None,
                "role": "user",
                "is_active": True,
            },
            {
                "id": GONE,
                "email": "gone@example.com",
                "password_hash": "hash-of-gone",
                "full_name": "Gone",
                "role": "user",
                "is_active": False,
            },
        ],
    )
    await connection.execute(
        text(
            """
            INSERT INTO documents (id, owner_id, filename, type, size_bytes, file_hash,
                                   storage_key)
            VALUES (gen_random_uuid(), :owner, 'old.pdf', 'pdf', 1, repeat('a', 64), 'key');
            """
        ),
        {"owner": ANNA},
    )
    await connection.execute(
        text(
            "INSERT INTO chat_sessions (id, user_id, title)"
            " VALUES ('00000000-0000-0000-0000-000000000002', :owner, 'An old question')"
        ),
        {"owner": ANNA},
    )
    question = {"role": "user", "content": "How long?", "sources": "[]", "model": None}
    answer = {"role": "assistant", "content": "Long.", "sources": "[]", "model": "m"}
    await connection.execute(text(OLD_MESSAGE), [question, answer])
    await connection.execute(
        text(
            "INSERT INTO usage_logs (id, user_id, operation, provider, model, input_tokens,"
            " output_tokens, cost_usd, latency_ms)"
            " VALUES (gen_random_uuid(), :owner, 'chat', 'openai', 'm', 10, 5, 0.0001, 20)"
        ),
        {"owner": ANNA},
    )


async def test_google_identity_is_added_without_touching_accounts_and_their_data(
    db_engine: AsyncEngine,
) -> None:
    """Starts with the database as it is today: accounts, roles, a document and a chat."""
    tables = ("users", "documents", "chat_sessions", "messages", "usage_logs")
    rows = "SELECT to_jsonb(t) - 'google_sub' - 'visitor_id' FROM {} t ORDER BY 1"
    async with db_engine.connect() as connection:
        transaction = await connection.begin()
        await connection.run_sync(migrate, BEFORE_GOOGLE)
        await add_accounts_with_data(connection)

        async def read() -> list[Any]:
            return [(await connection.scalars(text(rows.format(table)))).all() for table in tables]

        async def logins() -> list[Any]:
            query = "SELECT email, role, is_active, password_hash FROM users ORDER BY email"
            return [tuple(row) for row in await connection.execute(text(query))]

        before = await read()
        assert [len(table) for table in before] == [3, 1, 1, 2, 1]
        logins_before = await logins()
        assert logins_before == [
            ("admin@example.com", "admin", True, "hash-of-the-admin"),
            ("anna@example.com", "user", True, "hash-of-anna"),
            ("gone@example.com", "user", False, "hash-of-gone"),
        ]

        await connection.run_sync(migrate, "head")

        # Every row of every table is as it was: the same roles, passwords, documents, chats.
        assert await read() == before
        assert await logins() == logins_before
        # Nobody is connected with Google, whatever their email is.
        assert (await connection.scalars(text("SELECT google_sub FROM users"))).all() == [None] * 3
        # Code from before the migration does not name the new column. It still works.
        await connection.execute(
            text(OLD_USER),
            {
                "id": "00000000-0000-0000-0000-00000000000d",
                "email": "late@example.com",
                "password_hash": "hash",
                "full_name": None,
                "role": "user",
                "is_active": True,
            },
        )
        await connection.execute(text("DELETE FROM users WHERE email = 'late@example.com'"))

        await connection.run_sync(migrate, BEFORE_GOOGLE)
        assert await read() == before
        assert await logins() == logins_before
        await transaction.rollback()


@pytest.mark.parametrize(
    ("user", "rule"),
    [
        # No password and no Google account: nobody could ever log in.
        (
            {"email": "x@example.com", "password_hash": None, "google_sub": None},
            "ck_users_has_login_method",
        ),
        (
            {"email": "x@example.com", "password_hash": None, "google_sub": ""},
            "ck_users_google_sub_not_empty",
        ),
        # The Google account of somebody else.
        (
            {"email": "x@example.com", "password_hash": None, "google_sub": "111"},
            "uq_users_google_sub",
        ),
        (
            {"email": "x@example.com", "password_hash": "hash", "google_sub": "111"},
            "uq_users_google_sub",
        ),
        # The email of somebody else. It is not connected: it is refused.
        (
            {"email": "google@example.com", "password_hash": None, "google_sub": "999"},
            "uq_users_email",
        ),
    ],
)
async def test_database_refuses_accounts_that_break_the_google_rules(
    db_engine: AsyncEngine, user: dict[str, Any], rule: str
) -> None:
    async with db_engine.connect() as connection:
        transaction = await connection.begin()
        await connection.execute(
            text(GOOGLE_USER),
            {"email": "google@example.com", "password_hash": None, "google_sub": "111"},
        )

        with pytest.raises(IntegrityError, match=rule):
            await connection.execute(text(GOOGLE_USER), user)
        await transaction.rollback()


async def test_way_back_is_closed_while_accounts_without_a_password_exist(
    db_engine: AsyncEngine,
) -> None:
    """The old table cannot hold them. They are not deleted and get no invented password."""
    columns = "SELECT column_name FROM information_schema.columns WHERE table_name = 'users'"
    async with db_engine.connect() as connection:
        transaction = await connection.begin()
        await connection.run_sync(migrate, BEFORE_GOOGLE)
        await add_accounts_with_data(connection)
        await connection.run_sync(migrate, "head")
        await connection.execute(
            text(GOOGLE_USER),
            {"email": "google@example.com", "password_hash": None, "google_sub": "111"},
        )
        # Anna has connected her account later: she has both.
        await connection.execute(
            text("UPDATE users SET google_sub = '222' WHERE id = :id"), {"id": ANNA}
        )

        with pytest.raises(RuntimeError, match="1 accounts have no password"):
            await connection.run_sync(migrate, BEFORE_GOOGLE)

        # Nothing was changed by the attempt.
        assert "google_sub" in (await connection.scalars(text(columns))).all()
        assert (await connection.scalar(text("SELECT version_num FROM alembic_version"))) != (
            BEFORE_GOOGLE
        )
        assert (await connection.scalar(text("SELECT count(*) FROM users"))) == 4
        assert (await connection.scalar(text("SELECT count(*) FROM documents"))) == 1

        # After somebody has decided what happens to that account, the way back is open.
        await connection.execute(text("DELETE FROM users WHERE email = 'google@example.com'"))
        await connection.run_sync(migrate, BEFORE_GOOGLE)

        assert "google_sub" not in (await connection.scalars(text(columns))).all()
        # Anna kept her account, her password and her data. Only the connection is forgotten.
        anna = (
            await connection.execute(
                text("SELECT email, role, password_hash FROM users WHERE id = :id"), {"id": ANNA}
            )
        ).one()
        assert tuple(anna) == ("anna@example.com", "user", "hash-of-anna")
        assert (await connection.scalar(text("SELECT count(*) FROM documents"))) == 1
        assert (await connection.scalar(text("SELECT count(*) FROM messages"))) == 2
        with pytest.raises(IntegrityError, match="password_hash"):
            async with connection.begin_nested():
                await connection.execute(text("UPDATE users SET password_hash = NULL"))
        await transaction.rollback()


BEFORE_DELETIONS = "5d9c2e7a41b8"
OWNER = "aaaaaaaa-0000-4000-8000-000000000001"
DELETED = "bbbbbbbb-0000-4000-8000-000000000002"
ANOTHER = "cccccccc-0000-4000-8000-000000000003"
CLEANUP = """
    INSERT INTO document_deletions (id, document_id, owner_id, storage_key, status, attempts)
    VALUES (gen_random_uuid(), CAST(:document_id AS uuid), CAST(:owner_id AS uuid),
            :storage_key, :status, :attempts)"""


def cleanup(**changes: Any) -> dict[str, Any]:  # noqa: ANN401
    """A row that the database accepts, with the given changes."""
    row = {
        "document_id": DELETED,
        "owner_id": OWNER,
        "storage_key": f"{OWNER}/{DELETED}",
        "status": "pending",
        "attempts": 0,
    }
    return row | changes


@pytest.mark.parametrize(
    ("row", "rule"),
    [
        # The key of another document of the same owner, of another owner, and no key of ours.
        (
            cleanup(storage_key=f"{OWNER}/{ANOTHER}"),
            "ck_document_deletions_storage_key_of_document",
        ),
        (
            cleanup(storage_key=f"{ANOTHER}/{DELETED}"),
            "ck_document_deletions_storage_key_of_document",
        ),
        (cleanup(storage_key=f"../{DELETED}"), "ck_document_deletions_storage_key_of_document"),
        (cleanup(storage_key=f"{OWNER}/{DELETED}-thumbnail"), "storage_key_of_document"),
        (cleanup(attempts=-1), "ck_document_deletions_attempts_not_negative"),
        (cleanup(status="done"), "ck_document_deletions_status"),
    ],
)
async def test_database_refuses_cleanups_that_break_the_rules(
    db_engine: AsyncEngine, row: dict[str, Any], rule: str
) -> None:
    async with db_engine.connect() as connection:
        transaction = await connection.begin()

        with pytest.raises(IntegrityError, match=rule):
            await connection.execute(text(CLEANUP), row)
        await transaction.rollback()


async def test_database_keeps_one_cleanup_for_each_document(db_engine: AsyncEngine) -> None:
    async with db_engine.connect() as connection:
        transaction = await connection.begin()
        await connection.execute(text(CLEANUP), cleanup())

        with pytest.raises(IntegrityError, match="uq_document_deletions_document_id"):
            await connection.execute(text(CLEANUP), cleanup(status="confirming"))
        await transaction.rollback()


async def test_way_back_is_closed_while_cleanups_wait(db_engine: AsyncEngine) -> None:
    """Such a row is the only record of vectors and files that still have to be removed."""
    async with db_engine.connect() as connection:
        transaction = await connection.begin()
        await connection.execute(text(CLEANUP), cleanup(status="failed", attempts=10))

        with pytest.raises(RuntimeError, match="1 deleted documents are not cleaned up yet"):
            await connection.run_sync(migrate, BEFORE_DELETIONS)

        # Nothing was changed by the attempt.
        assert "document_deletions" in await connection.run_sync(table_names)
        assert (await connection.scalar(text("SELECT count(*) FROM document_deletions"))) == 1

        # After the clean-up is done, the way back is open, and so is the way forward again.
        await connection.execute(text("DELETE FROM document_deletions"))
        await connection.run_sync(migrate, BEFORE_DELETIONS)
        assert "document_deletions" not in await connection.run_sync(table_names)
        await connection.run_sync(migrate, "head")
        assert await connection.run_sync(table_names) == MODEL_TABLES
        await transaction.rollback()


BEFORE_VERIFIED = "7c1f5a92e3b4"


async def test_database_accepts_cleanups_that_are_looked_at_again(db_engine: AsyncEngine) -> None:
    async with db_engine.connect() as connection:
        transaction = await connection.begin()
        await connection.execute(text(CLEANUP), cleanup(status="verified"))
        await connection.execute(
            text("UPDATE document_deletions SET checks = 3 WHERE document_id = :id"),
            {"id": DELETED},
        )

        with pytest.raises(IntegrityError, match="ck_document_deletions_checks_not_negative"):
            await connection.execute(text("UPDATE document_deletions SET checks = -1"))
        await transaction.rollback()


async def test_way_back_keeps_the_cleanups_that_are_not_done(db_engine: AsyncEngine) -> None:
    """The version before removed a row where it becomes "verified" now. So only those go."""
    statuses = "SELECT status FROM document_deletions ORDER BY status"
    columns = (
        "SELECT column_name FROM information_schema.columns WHERE table_name = 'document_deletions'"
    )
    async with db_engine.connect() as connection:
        transaction = await connection.begin()
        await connection.execute(text(CLEANUP), cleanup(status="verified"))
        waiting = cleanup(document_id=ANOTHER, storage_key=f"{OWNER}/{ANOTHER}", attempts=2)
        await connection.execute(text(CLEANUP), waiting)

        await connection.run_sync(migrate, BEFORE_VERIFIED)

        assert (await connection.scalars(text(statuses))).all() == ["pending"]
        assert "checks" not in (await connection.scalars(text(columns))).all()
        with pytest.raises(IntegrityError, match="ck_document_deletions_status"):
            async with connection.begin_nested():
                await connection.execute(text(CLEANUP), cleanup(status="verified"))

        await connection.run_sync(migrate, "head")
        assert await connection.run_sync(table_names) == MODEL_TABLES
        assert "checks" in (await connection.scalars(text(columns))).all()
        await transaction.rollback()


# --- demo accounts and the chats of their logins ---

BEFORE_DEMO = "9e4a7b3c1d26"
DEMO_USER = """
    INSERT INTO users (id, email, password_hash, role)
    VALUES (:id, 'demo@example.com', 'hash', 'demo')"""


async def test_demo_role_and_visitors_arrive_without_changing_what_exists(
    db_engine: AsyncEngine,
) -> None:
    chats = "SELECT id, user_id, title, visitor_id FROM chat_sessions"
    async with db_engine.connect() as connection:
        transaction = await connection.begin()
        await connection.run_sync(migrate, BEFORE_DEMO)
        await connection.execute(
            text(OLD_USER),
            {
                "id": ANNA,
                "email": "anna@example.com",
                "password_hash": "hash",
                "full_name": "Anna Muster",
                "role": "user",
                "is_active": True,
            },
        )
        await connection.execute(
            text("INSERT INTO chat_sessions (id, user_id, title) VALUES (:id, :user, 'Old')"),
            {"id": GONE, "user": ANNA},
        )
        with pytest.raises(IntegrityError, match="ck_users_role"):
            async with connection.begin_nested():
                await connection.execute(text(DEMO_USER), {"id": ADMIN})

        await connection.run_sync(migrate, "head")

        # Every chat from before belongs to no login, like every chat of a normal account.
        (chat,) = (await connection.execute(text(chats))).all()
        assert (str(chat.id), str(chat.user_id), chat.title) == (GONE, ANNA, "Old")
        assert chat.visitor_id is None
        assert (await connection.scalar(text("SELECT role FROM users"))) == "user"
        await connection.execute(text(DEMO_USER), {"id": ADMIN})
        with pytest.raises(IntegrityError, match="ck_users_role"):
            async with connection.begin_nested():
                await connection.execute(text("UPDATE users SET role = 'owner'"))
        await transaction.rollback()


@pytest.mark.parametrize("what", ["a demo account", "a chat of a login"])
async def test_way_back_is_closed_while_demo_accounts_or_their_chats_exist(
    db_engine: AsyncEngine, what: str
) -> None:
    """A demo account must not become a normal one that can upload, with one shared history."""
    async with db_engine.connect() as connection:
        transaction = await connection.begin()
        role = "demo" if what == "a demo account" else "user"
        await connection.execute(
            text("INSERT INTO users (id, email, password_hash, role) VALUES (:id, :e, 'h', :r)"),
            {"id": ANNA, "e": "x@example.com", "r": role},
        )
        if what == "a chat of a login":
            await connection.execute(
                text(
                    "INSERT INTO chat_sessions (id, user_id, title, visitor_id)"
                    " VALUES (:id, :user, 'Mine', :visitor)"
                ),
                {"id": GONE, "user": ANNA, "visitor": ADMIN},
            )

        with pytest.raises(RuntimeError, match="cannot be undone while they exist"):
            await connection.run_sync(migrate, BEFORE_DEMO)

        # After they are removed on purpose, the way back is open.
        await connection.execute(text("DELETE FROM users"))
        await connection.run_sync(migrate, BEFORE_DEMO)
        columns = (
            "SELECT column_name FROM information_schema.columns WHERE table_name = 'chat_sessions'"
        )
        assert "visitor_id" not in (await connection.scalars(text(columns))).all()
        await connection.run_sync(migrate, "head")
        assert await connection.run_sync(table_names) == MODEL_TABLES
        await transaction.rollback()
