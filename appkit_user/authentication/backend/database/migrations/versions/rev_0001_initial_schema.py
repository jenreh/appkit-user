"""The schema of appkit-user 1.24, the first version that records revisions.

Written out instead of built from the entities, so that it stays the same when
the entities change. Databases without a record are compared with `metadata`.

Revision ID: 0001
Revises:
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

metadata = sa.MetaData()


def _user_id(ondelete: str, *, nullable: bool = False) -> sa.Column:
    return sa.Column(
        "user_id",
        sa.Integer(),
        sa.ForeignKey("auth_users.id", ondelete=ondelete),
        nullable=nullable,
    )


def _timestamp(name: str, *, timezone: bool = True) -> sa.Column:
    """A required time that defaults to the current one."""
    return sa.Column(
        name,
        sa.DateTime(timezone=timezone),
        server_default=sa.func.now(),
        nullable=False,
    )


sa.Table(
    "auth_users",
    metadata,
    sa.Column("email", sa.String(200), nullable=False),
    sa.Column("name", sa.String(200), nullable=True),
    sa.Column("avatar_url", sa.String(1500), nullable=True),
    sa.Column("_password", sa.String(200), nullable=True),
    sa.Column("is_verified", sa.Boolean(), nullable=False),
    sa.Column("is_admin", sa.Boolean(), nullable=False),
    sa.Column("is_active", sa.Boolean(), nullable=False),
    sa.Column("needs_password_reset", sa.Boolean(), nullable=False),
    sa.Column(
        "roles",
        sa.String().with_variant(postgresql.ARRAY(sa.String()), "postgresql"),
        nullable=False,
    ),
    _timestamp("last_login"),
    sa.Column("id", sa.Integer(), primary_key=True),
    _timestamp("created"),
    _timestamp("updated"),
    sa.UniqueConstraint("email"),
    sa.Index("ix_auth_users_id", "id"),
)

sa.Table(
    "auth_sessions",
    metadata,
    sa.Column("id", sa.Integer(), primary_key=True),
    _user_id("CASCADE"),
    sa.Column("session_id", sa.String(200), nullable=False),
    sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    _timestamp("created"),
    _timestamp("updated"),
    sa.UniqueConstraint("session_id"),
)

sa.Table(
    "auth_oauth_accounts",
    metadata,
    sa.Column("id", sa.Integer(), primary_key=True),
    _user_id("CASCADE"),
    sa.Column("provider", sa.String(50), nullable=False),
    sa.Column("account_id", sa.String(100), nullable=False),
    sa.Column("account_email", sa.String(200), nullable=False),
    # Encrypted by the entity. The database only sees text.
    sa.Column("access_token", sa.String(), nullable=False),
    sa.Column("refresh_token", sa.String(), nullable=True),
    sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
    sa.Column("token_type", sa.String(20), nullable=False),
    sa.Column("scope", sa.String(500), nullable=True),
    _timestamp("created"),
    _timestamp("updated"),
    sa.UniqueConstraint("provider", "account_id", name="uq_oauth_provider_account"),
    sa.Index("ix_oauth_accounts_user_id", "user_id"),
)

sa.Table(
    "auth_oauth_states",
    metadata,
    sa.Column("id", sa.Integer(), primary_key=True),
    _user_id("SET NULL", nullable=True),
    sa.Column("session_id", sa.String(200), nullable=False),
    sa.Column("state", sa.String(200), nullable=False),
    sa.Column("provider", sa.String(50), nullable=False),
    sa.Column("code_verifier", sa.String(200), nullable=True),
    sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    _timestamp("created"),
    _timestamp("updated"),
    sa.Index("ix_oauth_states_expires_at", "expires_at"),
)

sa.Table(
    "auth_password_reset_tokens",
    metadata,
    sa.Column("id", sa.Integer(), primary_key=True),
    _user_id("CASCADE"),
    sa.Column("token", sa.String(64), nullable=False),
    sa.Column("email", sa.String(200), nullable=True),
    sa.Column("reset_type", sa.String(50), nullable=False),
    sa.Column("is_used", sa.Boolean(), nullable=False),
    sa.Column("expires_at", sa.DateTime(), nullable=False),
    _timestamp("created"),
    _timestamp("updated"),
    sa.UniqueConstraint("token"),
    sa.Index("idx_password_reset_tokens_token_expires", "token", "expires_at"),
    sa.Index("idx_password_reset_tokens_user_id_used", "user_id", "is_used"),
)

sa.Table(
    "auth_password_history",
    metadata,
    sa.Column("id", sa.Integer(), primary_key=True),
    _user_id("CASCADE"),
    sa.Column("password_hash", sa.String(200), nullable=False),
    _timestamp("changed_at", timezone=False),
    sa.Column("change_reason", sa.String(50), nullable=True),
    _timestamp("created"),
    _timestamp("updated"),
    sa.UniqueConstraint(
        "user_id", "password_hash", name="uq_password_history_user_hash"
    ),
    sa.Index("idx_password_history_user_id_changed", "user_id", "changed_at"),
)

sa.Table(
    "auth_password_reset_requests",
    metadata,
    sa.Column("id", sa.Integer(), primary_key=True),
    sa.Column("email", sa.String(200), nullable=False),
    sa.Column("ip_address", sa.String(45), nullable=True),
    _timestamp("created"),
    _timestamp("updated"),
    sa.Index("idx_password_reset_requests_email_created", "email", "created"),
    sa.Index("idx_password_reset_requests_created", "created"),
)

sa.Table(
    "auth_login_throttle",
    metadata,
    sa.Column("key", sa.String(64), primary_key=True),
    sa.Column("failures", sa.Integer(), nullable=False),
    sa.Column("window_started_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
    sa.Index("idx_login_throttle_window_started", "window_started_at"),
)


def upgrade() -> None:
    metadata.create_all(op.get_bind(), checkfirst=False)
