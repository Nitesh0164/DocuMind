"""Keep the row of a deleted document after its clean-up, to look again from time to time.

Revision: 9e4a7b3c1d26
Follows: 7c1f5a92e3b4
Created: 2026-12-20 21:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "9e4a7b3c1d26"
down_revision: str | Sequence[str] | None = "7c1f5a92e3b4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# op.f(): this is the whole name already. Without it, the prefix would be added again.
_STATUS = op.f("ck_document_deletions_status")


def upgrade() -> None:
    # A new status and a counter. Rows of the version before keep their meaning.
    op.add_column(
        "document_deletions",
        sa.Column("checks", sa.Integer(), server_default="0", nullable=False),
    )
    op.create_check_constraint(
        op.f("ck_document_deletions_checks_not_negative"), "document_deletions", "checks >= 0"
    )
    op.drop_constraint(_STATUS, "document_deletions", type_="check")
    op.create_check_constraint(
        _STATUS,
        "document_deletions",
        "status IN ('pending', 'confirming', 'verified', 'failed')",
    )


def downgrade() -> None:
    # The version before removed a row at the moment where it becomes "verified" now. So
    # these rows are removed here: they name nothing that still has to be cleaned up.
    op.execute("DELETE FROM document_deletions WHERE status = 'verified'")
    op.drop_constraint(_STATUS, "document_deletions", type_="check")
    op.create_check_constraint(
        _STATUS, "document_deletions", "status IN ('pending', 'confirming', 'failed')"
    )
    op.drop_constraint(
        op.f("ck_document_deletions_checks_not_negative"), "document_deletions", type_="check"
    )
    op.drop_column("document_deletions", "checks")
