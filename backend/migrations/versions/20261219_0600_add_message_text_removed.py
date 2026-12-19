"""Remember if the citation check took text out of an answer.

Revision: 2b8d4f6a9c15
Follows: 7c1e94a2b6d3
Created: 2026-12-19 06:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "2b8d4f6a9c15"
down_revision: str | Sequence[str] | None = "7c1e94a2b6d3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # With a default in the database: every old row reads as false, which is "we do not
    # know of any removed text". PostgreSQL stores such a default once and rewrites no row.
    # Old code does not name the column, and its new rows get the default too.
    op.add_column(
        "messages",
        sa.Column("text_removed", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )


def downgrade() -> None:
    # The answers stay as they are. Only the note that something was removed is lost.
    op.drop_column("messages", "text_removed")
