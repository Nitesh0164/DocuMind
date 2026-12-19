"""Record which tools the agent used for an answer.

Revision: 7c1e94a2b6d3
Follows: 5d2f8b61c3ea
Created: 2026-12-18 23:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "7c1e94a2b6d3"
down_revision: str | Sequence[str] | None = "5d2f8b61c3ea"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Without a default: no existing row is rewritten, and each stays NULL, which means
    # "no agent". Old code does not know the column, and can still add and read messages.
    op.add_column(
        "messages",
        sa.Column("steps", postgresql.JSONB(none_as_null=True), nullable=True),
    )
    # NULL passes a check, so only a value that is not a list is refused.
    op.create_check_constraint(
        op.f("ck_messages_steps_is_list"), "messages", "jsonb_typeof(steps) = 'array'"
    )


def downgrade() -> None:
    # The answers and their sources stay. Only the list of the tools that were used is lost.
    op.drop_constraint(op.f("ck_messages_steps_is_list"), "messages", type_="check")
    op.drop_column("messages", "steps")
