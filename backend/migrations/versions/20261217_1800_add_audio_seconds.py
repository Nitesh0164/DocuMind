"""Record how many seconds of sound a call has used.

Revision: 5d2f8b61c3ea
Follows: 9a4c1e83d5f7
Created: 2026-12-17 18:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "5d2f8b61c3ea"
down_revision: str | Sequence[str] | None = "9a4c1e83d5f7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Existing rows have no sound, so they need no value. Old code can still add rows.
    op.add_column("usage_logs", sa.Column("audio_seconds", sa.Numeric(10, 3), nullable=True))
    op.create_check_constraint(
        op.f("ck_usage_logs_audio_seconds_positive"), "usage_logs", "audio_seconds > 0"
    )


def downgrade() -> None:
    # The costs stay. Only the seconds that explain them are lost.
    op.drop_constraint(op.f("ck_usage_logs_audio_seconds_positive"), "usage_logs", type_="check")
    op.drop_column("usage_logs", "audio_seconds")
