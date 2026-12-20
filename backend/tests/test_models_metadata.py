"""Checks on the model definitions. They need no database."""

from sqlalchemy import PrimaryKeyConstraint, UniqueConstraint

from app.models import Base

TABLES = list(Base.metadata.tables.values())


def test_all_tables_are_registered() -> None:
    assert set(Base.metadata.tables) == {
        "users",
        "documents",
        "chunks",
        "media_texts",
        "document_deletions",
        "chat_sessions",
        "messages",
        "usage_logs",
    }


def test_every_constraint_and_index_has_a_name() -> None:
    for table in TABLES:
        names = [item.name for item in table.constraints] + [item.name for item in table.indexes]
        assert all(names), f"{table.name}: {names}"


def test_every_foreign_key_is_indexed() -> None:
    """PostgreSQL does not do this by itself. Without it, deleting a user is slow."""

    for table in TABLES:
        foreign_keys = {key.parent.name for key in table.foreign_keys}
        indexed = {next(iter(index.columns)).name for index in table.indexes} | {
            next(iter(constraint.columns)).name
            for constraint in table.constraints
            if isinstance(constraint, PrimaryKeyConstraint | UniqueConstraint)
        }
        assert foreign_keys <= indexed, table.name
