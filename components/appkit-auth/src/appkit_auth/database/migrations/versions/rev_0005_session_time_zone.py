"""Session times with a time zone, where an older database has none.

Revision ID: 0005
Revises: 0004
"""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

# appkit-user wrote the expiry in UTC. The database filled in the other times, in
# its own time zone, which PostgreSQL also assumes when nothing else is given.
_CONVERSIONS = {
    "expires_at": "expires_at AT TIME ZONE 'UTC'",
    "created": None,
    "updated": None,
}


def upgrade() -> None:
    connection = op.get_bind()
    # SQLite stores no time zone, whatever the column is declared as.
    if connection.dialect.name != "postgresql":
        return
    for column in sa.inspect(connection).get_columns("auth_sessions"):
        name, type_ = column["name"], column["type"]
        if name in _CONVERSIONS and not getattr(type_, "timezone", True):
            op.alter_column(
                "auth_sessions",
                name,
                type_=sa.DateTime(timezone=True),
                postgresql_using=_CONVERSIONS[name],
            )
