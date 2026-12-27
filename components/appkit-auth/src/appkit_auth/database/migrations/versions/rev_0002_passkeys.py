"""Passkey credentials, stable user handles and pending challenges.

Revision ID: 0002
Revises: 0001
"""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

metadata = sa.MetaData()
# Foreign keys need a target in the metadata; this table is never created here.
sa.Table("auth_users", metadata, sa.Column("id", sa.Integer, primary_key=True))


def _base() -> list[sa.Column]:
    return [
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
    ]


def _user(*, nullable: bool = False) -> sa.Column:
    return sa.Column(
        "user_id",
        sa.Integer,
        sa.ForeignKey("auth_users.id", ondelete="CASCADE"),
        nullable=nullable,
    )


sa.Table(
    "auth_passkey_users",
    metadata,
    *_base(),
    _user(),
    sa.Column("handle", sa.LargeBinary, nullable=False, unique=True),
    sa.UniqueConstraint("user_id"),
)
sa.Table(
    "auth_passkeys",
    metadata,
    *_base(),
    _user(),
    sa.Column("credential_id", sa.LargeBinary, nullable=False, unique=True),
    sa.Column("public_key", sa.LargeBinary, nullable=False),
    sa.Column("name", sa.String(100), nullable=False),
    sa.Column("sign_count", sa.BigInteger, nullable=False),
    sa.Column("version", sa.Integer, nullable=False),
    sa.Column("transports", sa.JSON, nullable=False),
    sa.Column("device_type", sa.String(32), nullable=False),
    sa.Column("backed_up", sa.Boolean, nullable=False),
    sa.Column("last_used_at", sa.DateTime(timezone=True)),
    sa.Index("ix_auth_passkeys_user_id", "user_id"),
)
sa.Table(
    "auth_passkey_challenges",
    metadata,
    *_base(),
    _user(nullable=True),
    sa.Column("request_id", sa.String(64), nullable=False, unique=True),
    sa.Column("challenge", sa.LargeBinary, nullable=False),
    sa.Column("operation", sa.String(16), nullable=False),
    sa.Column("browser", sa.String(64), nullable=False),
    sa.Column("session", sa.String(64), nullable=False),
    sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    sa.UniqueConstraint("browser", "operation"),
    sa.Index("ix_auth_passkey_challenges_expires_at", "expires_at"),
)


def upgrade() -> None:
    for name in ("auth_passkey_users", "auth_passkeys", "auth_passkey_challenges"):
        metadata.tables[name].create(op.get_bind(), checkfirst=True)
