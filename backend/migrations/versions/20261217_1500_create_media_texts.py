"""Keep the texts that an AI model writes about images.

Revision: 9a4c1e83d5f7
Follows: e2b7d40c9a16
Created: 2026-12-17 15:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "9a4c1e83d5f7"
down_revision: str | Sequence[str] | None = "e2b7d40c9a16"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Only a new table. The code of the version before does not know it, and still works.
    op.create_table(
        "media_texts",
        sa.Column("document_id", sa.Uuid(), nullable=False),
        sa.Column("input_hash", sa.String(length=64), nullable=False),
        sa.Column("model", sa.String(length=100), nullable=False),
        sa.Column("prompt", sa.String(length=100), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("content <> ''", name=op.f("ck_media_texts_content_not_empty")),
        sa.CheckConstraint(
            "input_hash ~ '^[0-9a-f]{64}$'", name=op.f("ck_media_texts_input_hash_sha256")
        ),
        sa.ForeignKeyConstraint(
            ["document_id"],
            ["documents.id"],
            name=op.f("fk_media_texts_document_id_documents"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_media_texts")),
        sa.UniqueConstraint(
            "document_id",
            "input_hash",
            "model",
            "prompt",
            name=op.f("uq_media_texts_document_id_input_hash_model_prompt"),
        ),
    )


def downgrade() -> None:
    # The texts are lost. Documents that are ready keep theirs in ChromaDB.
    op.drop_table("media_texts")
