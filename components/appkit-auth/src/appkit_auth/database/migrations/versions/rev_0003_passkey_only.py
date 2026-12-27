"""Accounts that sign in with passkeys only, and the algorithm of each passkey.

Revision ID: 0003
Revises: 0002
"""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def _add_missing(table: str, *columns: sa.Column) -> None:
    present = {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}
    for column in columns:
        if column.name not in present:
            op.add_column(table, column)


def _flag(name: str) -> sa.Column:
    return sa.Column(name, sa.Boolean, nullable=False, server_default=sa.false())


def upgrade() -> None:
    _add_missing("auth_users", _flag("passkey_only"), _flag("passkey_review"))
    # Unknown for passkeys that were added before.
    _add_missing("auth_passkeys", sa.Column("algorithm", sa.Integer))
