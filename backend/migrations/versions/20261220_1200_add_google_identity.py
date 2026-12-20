"""Let an account belong to a Google account, and exist without a password.

Revision: 5d9c2e7a41b8
Follows: 2b8d4f6a9c15
Created: 2026-12-20 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "5d9c2e7a41b8"
down_revision: str | Sequence[str] | None = "2b8d4f6a9c15"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # No existing row is changed. Every account keeps its password, and NULL here means
    # "not connected with Google". Nothing is connected by a matching email.
    op.add_column("users", sa.Column("google_sub", sa.String(length=255), nullable=True))
    # Unique, but many rows may be NULL: for PostgreSQL two NULLs are never equal.
    op.create_unique_constraint(op.f("uq_users_google_sub"), "users", ["google_sub"])
    op.create_check_constraint(op.f("ck_users_google_sub_not_empty"), "users", "google_sub <> ''")
    # An account that is made with Google has no password.
    op.alter_column("users", "password_hash", existing_type=sa.String(length=255), nullable=True)
    # All existing rows have a password, so this rule is true for them from the start.
    op.create_check_constraint(
        op.f("ck_users_has_login_method"),
        "users",
        "password_hash IS NOT NULL OR google_sub IS NOT NULL",
    )


def downgrade() -> None:
    # An account without a password cannot live in the old table. It is not deleted and it
    # gets no invented password: its documents and chats would be lost, or nobody could log
    # in. So the way back is closed until somebody has decided what happens to them.
    without_password = op.get_bind().scalar(
        sa.text("SELECT count(*) FROM users WHERE password_hash IS NULL")
    )
    if without_password:
        raise RuntimeError(
            f"{without_password} accounts have no password, because they were made with"
            " Google. This migration cannot be undone while they exist."
        )
    # This also forgets which accounts are connected with Google. Make a backup first.
    op.drop_constraint(op.f("ck_users_has_login_method"), "users", type_="check")
    op.alter_column("users", "password_hash", existing_type=sa.String(length=255), nullable=False)
    op.drop_constraint(op.f("ck_users_google_sub_not_empty"), "users", type_="check")
    op.drop_constraint(op.f("uq_users_google_sub"), "users", type_="unique")
    op.drop_column("users", "google_sub")
