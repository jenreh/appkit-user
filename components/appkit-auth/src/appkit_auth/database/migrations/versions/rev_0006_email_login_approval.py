"""Cross-device email login approvals.

Revision ID: 0006
Revises: 0005
"""

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

metadata = sa.MetaData()
sa.Table("auth_users", metadata, sa.Column("id", sa.Integer, primary_key=True))
attempts = sa.Table(
    "auth_email_login_attempts",
    metadata,
    sa.Column("request_id", sa.String(64), primary_key=True),
    sa.Column("browser_hash", sa.String(64), nullable=False),
    sa.Column("token_hash", sa.String(64), unique=True, nullable=False),
    sa.Column("code_mac", sa.String(64), nullable=False),
    sa.Column("expires_at", sa.DateTime(timezone=True), index=True, nullable=False),
    sa.Column(
        "user_id", sa.Integer, sa.ForeignKey("auth_users.id", ondelete="CASCADE")
    ),
    sa.Column("attempts_left", sa.Integer, nullable=False),
    sa.Column("approved_method", sa.String(12)),
)


def upgrade() -> None:
    attempts.create(op.get_bind(), checkfirst=True)
