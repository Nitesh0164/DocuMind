"""Give users a name.

Revision: e2b7d40c9a16
Follows: c4e8a15f7b26
Created: 2026-12-17 11:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e2b7d40c9a16"
down_revision: str | Sequence[str] | None = "c4e8a15f7b26"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # May be NULL: nobody told us the names of existing users, and we do not invent them.
    op.add_column("users", sa.Column("full_name", sa.String(length=100), nullable=True))
    op.create_check_constraint(op.f("ck_users_full_name_not_empty"), "users", "full_name <> ''")


def downgrade() -> None:
    # This also deletes all names. Make a backup first.
    op.drop_constraint(op.f("ck_users_full_name_not_empty"), "users", type_="check")
    op.drop_column("users", "full_name")
