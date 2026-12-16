"""Mark usage rows whose cost is only an estimate.

Revision: 7b1f4c2a9e35
Follows: d36472cff5b8
Created: 2026-12-16 10:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "7b1f4c2a9e35"
down_revision: str | Sequence[str] | None = "d36472cff5b8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # The default fills existing rows: their costs are real.
    op.add_column(
        "usage_logs",
        sa.Column("is_estimate", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("usage_logs", "is_estimate")
