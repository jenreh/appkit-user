import functools
import logging
import secrets
from datetime import UTC, datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Unicode,
    UniqueConstraint,
    false,
)
from sqlalchemy.orm import (
    Mapped,
    mapped_column,
    relationship,
)
from sqlalchemy.sql import func
from sqlalchemy_utils import StringEncryptedType
from sqlalchemy_utils.types.encrypted.encrypted_type import FernetEngine

from appkit_commons.database.entities import ArrayType, Base, Entity, get_cipher_key
from appkit_commons.security import check_password_hash, generate_password_hash

logger = logging.getLogger(__name__)


@functools.cache
def _dummy_password_hash() -> str:
    """Hash of a random secret, built with the default hashing parameters.

    Built on first use, so it always follows the current hashing defaults.
    """
    return generate_password_hash(secrets.token_urlsafe(32))


class UserEntity(Entity, Base):
    """User model with relationships to roles and OAuth accounts."""

    __tablename__ = "auth_users"

    email: Mapped[str | None] = mapped_column(String(200), nullable=False, unique=True)
    name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    avatar_url: Mapped[str | None] = mapped_column(String(1500), nullable=True)
    _password: Mapped[str] = mapped_column(String(200), nullable=True)
    is_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    needs_password_reset: Mapped[bool] = mapped_column(Boolean, default=False)
    roles: Mapped[list[str]] = mapped_column(ArrayType(), default=list, nullable=False)
    # Set when the user signs in with passkeys only. There is no hash then.
    passkey_only: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false(), nullable=False
    )
    passkey_review: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false(), nullable=False
    )
    last_login: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    oauth_accounts: Mapped[list[OAuthAccountEntity]] = relationship(
        "OAuthAccountEntity",
        back_populates="user",
        lazy="select",
        cascade="all, delete-orphan",
    )
    oauth_states: Mapped[list[OAuthStateEntity]] = relationship(
        "OAuthStateEntity",
        back_populates="user",
        lazy="select",
        # No delete: oauth_states use SET NULL on foreign key delete
        cascade="save-update, merge",
    )
    sessions: Mapped[list[UserSessionEntity]] = relationship(
        "UserSessionEntity",
        back_populates="user",
        lazy="selectin",
        cascade="all, delete-orphan",
    )

    passkeys: Mapped[list[PasskeyEntity]] = relationship(cascade="all, delete-orphan")
    passkey_handles: Mapped[list[PasskeyUserEntity]] = relationship(
        cascade="all, delete-orphan"
    )
    passkey_challenges: Mapped[list[PasskeyChallengeEntity]] = relationship(
        cascade="all, delete-orphan"
    )

    @property
    def password(self) -> str:
        raise AttributeError("password is not a readable attribute")

    @password.setter
    def password(self, password: str) -> None:
        self._password = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        if not self._password:
            # OAuth-only accounts have no hash. Do the same scrypt work against a
            # dummy hash so they fail like, and as slowly as, a wrong password.
            check_password_hash(_dummy_password_hash(), password)
            return False
        return check_password_hash(self._password, password)

    def to_dict(self) -> dict:
        """Convert user to dictionary."""
        return {
            "user_id": self.id,
            "email": self.email,
            "name": self.name,
            "avatar_url": self.avatar_url,
            "is_verified": self.is_verified,
            "is_admin": self.is_admin,
            "is_active": self.is_active,
            "needs_password_reset": self.needs_password_reset,
            "roles": self.roles,
            "last_login": self.last_login.isoformat() if self.last_login else None,
        }


class UserSessionEntity(Entity, Base):
    """User session model for tracking user sessions."""

    __tablename__ = "auth_sessions"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("auth_users.id", ondelete="CASCADE"),
        nullable=False,
    )
    session_id: Mapped[str] = mapped_column(String(200), nullable=False, unique=True)
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )

    # Relationships
    user: Mapped[UserEntity] = relationship(back_populates="sessions", lazy="selectin")

    def is_expired(self) -> bool:
        """Check if the session is expired."""
        # Ensure both datetimes are offset-aware for comparison
        expires_at = self.expires_at
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=UTC)
        now = datetime.now(UTC)
        return now >= expires_at

    def to_dict(self) -> dict[str, str | int]:
        """Convert session to dictionary."""
        return {
            "id": self.id,
            "user_id": self.user_id,
            "session_id": self.session_id,
            "expires_at": self.expires_at.isoformat(),
        }


class OAuthAccountEntity(Entity, Base):
    """OAuth account linking users to external providers with token management."""

    __tablename__ = "auth_oauth_accounts"

    id: Mapped[int] = mapped_column(primary_key=True)

    user_id: Mapped[int] = mapped_column(
        ForeignKey("auth_users.id", ondelete="CASCADE"),
        nullable=False,
    )
    provider: Mapped[str] = mapped_column(
        String(50), nullable=False
    )  # e.g., "github", "azure"
    account_id: Mapped[str] = mapped_column(
        String(100), nullable=False
    )  # Provider's user ID
    account_email: Mapped[str] = mapped_column(
        String(200), nullable=False
    )  # Provider's email
    access_token: Mapped[str] = mapped_column(
        StringEncryptedType(Unicode, get_cipher_key, FernetEngine)
    )
    refresh_token: Mapped[str | None] = mapped_column(
        StringEncryptedType(Unicode, get_cipher_key, FernetEngine)
    )
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )  # Token expiration
    token_type: Mapped[str] = mapped_column(String(20), default="Bearer")
    scope: Mapped[str | None] = mapped_column(String(500))

    # Relationships
    user: Mapped[UserEntity] = relationship(back_populates="oauth_accounts")

    __table_args__ = (
        UniqueConstraint("provider", "account_id", name="uq_oauth_provider_account"),
        Index("ix_oauth_accounts_user_id", "user_id"),
    )


class OAuthStateEntity(Entity, Base):
    """OAuth state for CSRF protection with session management."""

    __tablename__ = "auth_oauth_states"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("auth_users.id", ondelete="SET NULL"),
        nullable=True,
    )
    session_id: Mapped[str] = mapped_column(String(200), nullable=False)
    state: Mapped[str] = mapped_column(String(200), nullable=False)
    provider: Mapped[str] = mapped_column(String(50), nullable=False)
    # PKCE code_verifier tied to the state (nullable for providers not using PKCE)
    code_verifier: Mapped[str | None] = mapped_column(String(200), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )  # OAuth state expiration

    user: Mapped[UserEntity | None] = relationship(
        "UserEntity", back_populates="oauth_states", lazy="select"
    )

    __table_args__ = (Index("ix_oauth_states_expires_at", "expires_at"),)


class PasswordResetTokenEntity(Entity, Base):
    """Password reset token for handling password reset requests."""

    __tablename__ = "auth_password_reset_tokens"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("auth_users.id", ondelete="CASCADE"),
        nullable=False,
    )
    token: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    email: Mapped[str | None] = mapped_column(String(200), nullable=True)
    reset_type: Mapped[str] = mapped_column(String(50), nullable=False)
    is_used: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)

    def is_expired(self) -> bool:
        """Check if the token is expired."""
        expires_at = self.expires_at
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=UTC)
        now = datetime.now(UTC)
        return now >= expires_at

    def is_valid(self) -> bool:
        """Check if the token is valid (not used and not expired)."""
        return not self.is_used and not self.is_expired()

    __table_args__ = (
        Index("idx_password_reset_tokens_token_expires", "token", "expires_at"),
        Index("idx_password_reset_tokens_user_id_used", "user_id", "is_used"),
    )


class PasswordHistoryEntity(Entity, Base):
    """Password history tracking for preventing password reuse."""

    __tablename__ = "auth_password_history"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("auth_users.id", ondelete="CASCADE"),
        nullable=False,
    )
    password_hash: Mapped[str] = mapped_column(String(200), nullable=False)
    changed_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )
    change_reason: Mapped[str | None] = mapped_column(String(50), nullable=True)

    __table_args__ = (
        UniqueConstraint(
            "user_id", "password_hash", name="uq_password_history_user_hash"
        ),
        Index("idx_password_history_user_id_changed", "user_id", "changed_at"),
    )


class PasswordResetRequestEntity(Entity, Base):
    """Password reset request for rate limiting."""

    __tablename__ = "auth_password_reset_requests"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(200), nullable=False)
    ip_address: Mapped[str | None] = mapped_column(String(45), nullable=True)

    __table_args__ = (
        Index("idx_password_reset_requests_email_created", "email", "created"),
        Index("idx_password_reset_requests_created", "created"),
    )


class LoginThrottleEntity(Base):
    """Failed-login counter for one throttle key (hashed email or client)."""

    __tablename__ = "auth_login_throttle"

    # SHA-256 hex of "<kind>:<value>": no email or address is stored in clear.
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    failures: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    window_started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    locked_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    __table_args__ = (Index("idx_login_throttle_window_started", "window_started_at"),)


class AuthClientEntity(Entity, Base):
    """Another app that may sign in with its own secret."""

    __tablename__ = "auth_clients"

    client_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    # SHA-256 of the secret, which is long and random.
    secret_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    permissions: Mapped[list[str]] = mapped_column(
        ArrayType(), default=list, nullable=False
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    last_used_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class PasskeyUserEntity(Entity, Base):
    """Stable WebAuthn user handles, independent of email addresses."""

    __tablename__ = "auth_passkey_users"
    user_id: Mapped[int] = mapped_column(
        ForeignKey("auth_users.id", ondelete="CASCADE"), unique=True
    )
    handle: Mapped[bytes] = mapped_column(LargeBinary, unique=True)


class PasskeyEntity(Entity, Base):
    """Public credentials. Private keys never leave the authenticator."""

    __tablename__ = "auth_passkeys"
    user_id: Mapped[int] = mapped_column(
        ForeignKey("auth_users.id", ondelete="CASCADE"), index=True
    )
    credential_id: Mapped[bytes] = mapped_column(LargeBinary, unique=True)
    public_key: Mapped[bytes] = mapped_column(LargeBinary)
    name: Mapped[str] = mapped_column(String(100))
    algorithm: Mapped[int | None] = mapped_column(Integer)
    sign_count: Mapped[int] = mapped_column(BigInteger)
    version: Mapped[int] = mapped_column(Integer, default=0)
    transports: Mapped[list[str]] = mapped_column(JSON, default=list)
    device_type: Mapped[str] = mapped_column(String(32))
    backed_up: Mapped[bool] = mapped_column(Boolean)
    last_used_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class PasskeyChallengeEntity(Entity, Base):
    """Pending operations with single-use, browser-bound challenges."""

    __tablename__ = "auth_passkey_challenges"
    __table_args__ = (UniqueConstraint("browser", "operation"),)
    request_id: Mapped[str] = mapped_column(String(64), unique=True)
    challenge: Mapped[bytes] = mapped_column(LargeBinary)
    operation: Mapped[str] = mapped_column(String(16))
    browser: Mapped[str] = mapped_column(String(64))
    session: Mapped[str] = mapped_column(String(64))
    user_id: Mapped[int | None] = mapped_column(
        ForeignKey("auth_users.id", ondelete="CASCADE"), nullable=True
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class EmailLoginAttemptEntity(Base):
    """An email link and browser code for one sign-in attempt."""

    __tablename__ = "auth_email_login_attempts"

    request_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    browser_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    code_mac: Mapped[str] = mapped_column(String(64), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), index=True, nullable=False
    )
    user_id: Mapped[int | None] = mapped_column(
        ForeignKey("auth_users.id", ondelete="CASCADE"), nullable=True
    )
    attempts_left: Mapped[int] = mapped_column(Integer, nullable=False)
    approved_method: Mapped[str | None] = mapped_column(String(12), nullable=True)
