"""Allow the role "demo", and let a chat belong to one login of a demo account.

Revision: 9a3e6c1d7f24
Follows: 9e4a7b3c1d26
Created: 2026-12-21 09:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "9a3e6c1d7f24"
down_revision: str | Sequence[str] | None = "9e4a7b3c1d26"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OLD_ROLES = "role IN ('user', 'admin')"
_NEW_ROLES = "role IN ('user', 'admin', 'demo')"


def upgrade() -> None:
    # The role is text with a rule that lists its values. A rule cannot be changed, so
    # it is replaced. No existing row is changed: both old values are still allowed.
    op.drop_constraint(op.f("ck_users_role"), "users", type_="check")
    op.create_check_constraint(op.f("ck_users_role"), "users", _NEW_ROLES)
    # NULL for every chat that exists, and for every chat of a normal account.
    op.add_column("chat_sessions", sa.Column("visitor_id", sa.Uuid(), nullable=True))


def downgrade() -> None:
    # The old table knows neither demo accounts nor their logins. A demo account is not
    # turned into a normal one here: it would keep its password, which many people know,
    # and it could suddenly upload and delete. Its chats would become one shared history.
    # So the way back is closed until somebody has removed these accounts on purpose.
    demo_accounts = op.get_bind().scalar(sa.text("SELECT count(*) FROM users WHERE role = 'demo'"))
    visitor_chats = op.get_bind().scalar(
        sa.text("SELECT count(*) FROM chat_sessions WHERE visitor_id IS NOT NULL")
    )
    if demo_accounts or visitor_chats:
        raise RuntimeError(
            f"{demo_accounts} demo accounts and {visitor_chats} chats of their logins exist."
            " This migration cannot be undone while they exist."
        )
    op.drop_column("chat_sessions", "visitor_id")
    op.drop_constraint(op.f("ck_users_role"), "users", type_="check")
    op.create_check_constraint(op.f("ck_users_role"), "users", _OLD_ROLES)
