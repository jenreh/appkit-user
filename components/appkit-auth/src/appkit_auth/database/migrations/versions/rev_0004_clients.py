"""Client apps that sign in with the client credentials grant.

Revision ID: 0004
Revises: 0003
"""

import sqlalchemy as sa
from alembic import op

from appkit_commons.database.entities import ArrayType

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

metadata = sa.MetaData()
sa.Table(
    "auth_clients",
    metadata,
    sa.Column("id", sa.Integer, primary_key=True, index=True),
    sa.Column(
        "created",
        sa.DateTime(timezone=True),
        nullable=False,
        server_default=sa.func.now(),
    ),
    sa.Column(
        "updated",
        sa.DateTime(timezone=True),
        nullable=False,
        server_default=sa.func.now(),
    ),
    sa.Column("client_id", sa.String(64), nullable=False, unique=True),
    sa.Column("name", sa.String(100), nullable=False),
    sa.Column("secret_hash", sa.String(64), nullable=False),
    sa.Column("permissions", ArrayType(), nullable=False),
    sa.Column("is_active", sa.Boolean, nullable=False),
    sa.Column("last_used_at", sa.DateTime(timezone=True)),
)


def upgrade() -> None:
    metadata.tables["auth_clients"].create(op.get_bind(), checkfirst=True)
