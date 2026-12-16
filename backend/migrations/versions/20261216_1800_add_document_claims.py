"""Let a worker claim a document, so that only one processes it at a time.

Revision: c4e8a15f7b26
Follows: 7b1f4c2a9e35
Created: 2026-12-16 18:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c4e8a15f7b26"
down_revision: str | Sequence[str] | None = "7b1f4c2a9e35"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "documents", sa.Column("attempts", sa.Integer(), server_default="0", nullable=False)
    )
    op.add_column("documents", sa.Column("claim_id", sa.Uuid(), nullable=True))
    op.add_column(
        "documents", sa.Column("claimed_until", sa.DateTime(timezone=True), nullable=True)
    )
    op.create_check_constraint(
        op.f("ck_documents_attempts_not_negative"), "documents", "attempts >= 0"
    )
    # Nothing has set "processing" before this version, so no existing row breaks this.
    op.create_check_constraint(
        op.f("ck_documents_claimed_while_processing"),
        "documents",
        "(status = 'processing') = (claimed_until IS NOT NULL)"
        " AND (status NOT IN ('processing', 'ready') OR claim_id IS NOT NULL)",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_documents_claimed_while_processing"), "documents", type_="check")
    op.drop_constraint(op.f("ck_documents_attempts_not_negative"), "documents", type_="check")
    op.drop_column("documents", "claimed_until")
    op.drop_column("documents", "claim_id")
    op.drop_column("documents", "attempts")
