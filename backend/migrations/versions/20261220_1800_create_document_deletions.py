"""Remember what must be cleaned up after a document is deleted.

Revision: 7c1f5a92e3b4
Follows: 5d9c2e7a41b8
Created: 2026-12-20 18:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "7c1f5a92e3b4"
down_revision: str | Sequence[str] | None = "5d9c2e7a41b8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Only a new table. The code of the version before does not know it, and still works.
    # No foreign keys: a row here must outlive its document, and later its owner.
    op.create_table(
        "document_deletions",
        sa.Column("document_id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("storage_key", sa.String(length=255), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "pending",
                "confirming",
                "failed",
                name="status",
                native_enum=False,
                create_constraint=True,
                length=20,
            ),
            server_default="pending",
            nullable=False,
        ),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("last_error", sa.String(length=50), nullable=True),
        sa.Column(
            "next_attempt_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "attempts >= 0", name=op.f("ck_document_deletions_attempts_not_negative")
        ),
        sa.CheckConstraint(
            "storage_key = owner_id::text || '/' || document_id::text",
            name=op.f("ck_document_deletions_storage_key_of_document"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_document_deletions")),
        sa.UniqueConstraint("document_id", name=op.f("uq_document_deletions_document_id")),
    )
    op.create_index(
        op.f("ix_document_deletions_next_attempt_at"),
        "document_deletions",
        ["next_attempt_at"],
        unique=False,
    )


def downgrade() -> None:
    # A row here is the only record of vectors and files that still have to be removed.
    # Without it, nobody would ever find them. So the way back is closed while rows exist.
    waiting = op.get_bind().scalar(sa.text("SELECT count(*) FROM document_deletions"))
    if waiting:
        raise RuntimeError(
            f"{waiting} deleted documents are not cleaned up yet. Let the worker finish, or"
            " look at the failed ones. This migration cannot be undone while they exist."
        )
    op.drop_index(op.f("ix_document_deletions_next_attempt_at"), table_name="document_deletions")
    op.drop_table("document_deletions")
