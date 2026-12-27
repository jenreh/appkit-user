"""Resets and changes passwords."""

import logging
import secrets
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from datetime import datetime, timedelta
from typing import Final, Protocol

from appkit_auth.background import run_in_background
from appkit_auth.clock import Clock
from appkit_auth.configuration import PasswordResetConfig
from appkit_auth.hashing import hash_password, matches_any_password, verify_password
from appkit_auth.passwords.domain import (
    ChangePasswordOutcome,
    ConfirmResetOutcome,
    PasswordResetType,
    RequestResetOutcome,
    ResetToken,
    ResetTokenStatus,
    TokenInspection,
)
from appkit_auth.users import EMAIL_REGEX, User, get_name_from_email
from appkit_auth.users.password_policy import broken_rules

logger = logging.getLogger(__name__)


_TOKEN_BYTES: Final = 48
# How many of the latest passwords can't be used again.
_HISTORY_DEPTH: Final = 6


class ResetTokenAdder(Protocol):
    """Saves a new reset token."""

    async def add(
        self,
        user: User,
        token: str,
        reset_type: PasswordResetType,
        expires_at: datetime,
    ) -> None: ...


class ResetTokenStore(ResetTokenAdder, Protocol):
    """Where the reset tokens are kept."""

    async def find(self, token: str) -> ResetToken | None: ...

    async def use(self, token_id: int) -> bool:
        """Mark the token as used. False if it already was."""
        ...

    async def use_all(self, user_id: int) -> None:
        """Mark every open token of the user as used."""
        ...


class PasswordHistory(Protocol):
    """The earlier passwords of the users."""

    async def recent_hashes(self, user_id: int, limit: int) -> list[str]: ...
    async def add(
        self, user_id: int, password_hash: str, reason: str, changed_at: datetime
    ) -> None: ...


class ResetRequestLog(Protocol):
    """Counts the reset requests per address."""

    async def count_since(self, email: str, since: datetime) -> int: ...
    async def add(self, email: str) -> None: ...


class PasswordUserStore(Protocol):
    """The users and their current passwords."""

    async def find(self, user_id: int) -> User | None: ...
    async def find_by_email(self, email: str) -> User | None: ...
    async def save(self, user: User) -> User: ...
    async def password_hash(self, user_id: int) -> str | None: ...
    async def set_password(self, user_id: int, password_hash: str) -> None: ...


class SessionRevoker(Protocol):
    """Ends the sessions of a user."""

    async def remove_all(self, user_id: int) -> int: ...


class PasswordUnitOfWork(Protocol):
    """One transaction."""

    @property
    def users(self) -> PasswordUserStore: ...
    @property
    def sessions(self) -> SessionRevoker: ...
    @property
    def reset_tokens(self) -> ResetTokenStore: ...
    @property
    def password_history(self) -> PasswordHistory: ...
    @property
    def reset_requests(self) -> ResetRequestLog: ...


class ResetMailer(Protocol):
    """Sends the reset link."""

    async def send_password_reset_email(
        self,
        to_email: str,
        reset_link: str,
        user_name: str,
        reset_type: PasswordResetType,
    ) -> bool: ...

    async def send_security_notice(
        self, to_email: str, user_name: str, notice: str
    ) -> bool: ...


class ResetTokenIssuer:
    """Creates reset tokens in the transaction of the caller."""

    def __init__(self, lifetime: timedelta, clock: Clock) -> None:
        self._lifetime = lifetime
        self._clock = clock

    async def issue(
        self, tokens: ResetTokenAdder, user: User, reset_type: PasswordResetType
    ) -> str:
        """Save a new token and return it. This is the only time it is known."""
        token = secrets.token_urlsafe(_TOKEN_BYTES)
        await tokens.add(user, token, reset_type, self._clock() + self._lifetime)
        return token


class PasswordResetService:
    """Resets forgotten passwords and changes known ones.

    Both ways follow the same rules: the password policy, no reuse of the last
    passwords, and the end of all sessions and reset tokens, so that neither
    outlives the old password.
    """

    def __init__(  # noqa: PLR0913 - all of them are dependencies
        self,
        unit_of_work: Callable[[], AbstractAsyncContextManager[PasswordUnitOfWork]],
        tokens: ResetTokenIssuer,
        clock: Clock,
        *,
        config: PasswordResetConfig,
        reset_url: str,
        find_mailer: Callable[[], ResetMailer | None],
    ) -> None:
        self._unit_of_work = unit_of_work
        self._tokens = tokens
        self._clock = clock
        self._config = config
        self._reset_url = reset_url
        self._find_mailer = find_mailer

    async def request_reset(self, email: str) -> RequestResetOutcome:
        """Send a reset link to a registered address.

        Neither the outcome nor the response time tells whether the address is
        registered. So errors are only logged, and the email is sent in the
        background.
        """
        email = email.strip().lower()
        if not EMAIL_REGEX.match(email):
            return RequestResetOutcome.INVALID_EMAIL
        try:
            await self._send_link(email)
        except Exception:
            logger.exception("Password reset request failed")
        return RequestResetOutcome.ACCEPTED

    async def inspect_token(self, token: str) -> TokenInspection:
        """Check a token without using it, and tell whose password it resets."""
        async with self._unit_of_work() as work:
            stored = await work.reset_tokens.find(token)
            if stored is None:
                return TokenInspection(ResetTokenStatus.UNKNOWN)
            status = stored.status(self._clock())
            if status is not ResetTokenStatus.VALID:
                return TokenInspection(status)
            user = await work.users.find(stored.user_id)
        if user is None:
            return TokenInspection(ResetTokenStatus.USER_NOT_FOUND)
        return TokenInspection(ResetTokenStatus.VALID, user)

    async def confirm_reset(self, token: str, new_password: str) -> ConfirmResetOutcome:
        """Set a new password and use the token up, in one transaction."""
        if broken_rules(new_password):
            return ConfirmResetOutcome.INVALID_PASSWORD
        async with self._unit_of_work() as work:
            stored = await work.reset_tokens.find(token)
            if stored is None or (
                stored.status(self._clock()) is not ResetTokenStatus.VALID
            ):
                return ConfirmResetOutcome.INVALID_TOKEN
            if await self._is_reused(work, stored.user_id, new_password):
                return ConfirmResetOutcome.PASSWORD_REUSED
            user = await work.users.find(stored.user_id)
            if user is None:
                return ConfirmResetOutcome.USER_NOT_FOUND
            if user.passkey_only:
                return ConfirmResetOutcome.INVALID_TOKEN
            # Another request may have used the token in the meantime.
            if not await work.reset_tokens.use(stored.token_id):
                return ConfirmResetOutcome.INVALID_TOKEN
            # Whoever had the password may have added a passkey.
            user = user.model_copy(update={"passkey_review": True})
            await self._set_password(work, user, new_password, stored.reset_type)
        logger.info("Password reset: user_id=%s", user.user_id)
        return ConfirmResetOutcome.SUCCESS

    async def change_password(
        self, user_id: int, current_password: str, new_password: str
    ) -> ChangePasswordOutcome:
        """Change the password of a signed-in user, who has to know the old one."""
        if broken_rules(new_password):
            return ChangePasswordOutcome.INVALID_PASSWORD
        async with self._unit_of_work() as work:
            user = await work.users.find(user_id)
            if user is None:
                return ChangePasswordOutcome.USER_NOT_FOUND
            current_hash = await work.users.password_hash(user_id)
            if not await verify_password(current_hash, current_password):
                return ChangePasswordOutcome.INCORRECT_CURRENT_PASSWORD
            if await self._is_reused(work, user_id, new_password):
                return ChangePasswordOutcome.PASSWORD_REUSED
            await self._set_password(
                work, user, new_password, PasswordResetType.USER_INITIATED
            )
        logger.info("Password changed: user_id=%s", user_id)
        return ChangePasswordOutcome.SUCCESS

    async def _send_link(self, email: str) -> None:
        async with self._unit_of_work() as work:
            since = self._clock() - timedelta(hours=1)
            requests = await work.reset_requests.count_since(email, since)
            if requests >= self._config.max_requests_per_hour:
                logger.warning("Too many password reset requests for one address")
                return
            await work.reset_requests.add(email)
            user = await work.users.find_by_email(email)
            if user is None:
                logger.info("Password reset requested for an unknown address")
                return
            if user.passkey_only:
                run_in_background(self._mail_disabled(user))
                return
            token = await self._tokens.issue(
                work.reset_tokens, user, PasswordResetType.USER_INITIATED
            )
        run_in_background(self._mail_link(user, token))

    async def _mail_link(self, user: User, token: str) -> None:
        mailer = self._find_mailer()
        if mailer is None:
            logger.error("No email provider is configured for password resets")
            return
        try:
            sent = await mailer.send_password_reset_email(
                to_email=user.email,
                reset_link=f"{self._reset_url}?token={token}",
                user_name=get_name_from_email(user.email, user.name) or "",
                reset_type=PasswordResetType.USER_INITIATED,
            )
        except Exception:
            logger.exception("Password reset email failed: user_id=%s", user.user_id)
            return
        if sent:
            logger.info("Password reset email sent: user_id=%s", user.user_id)
        else:
            logger.error("Password reset email not sent: user_id=%s", user.user_id)

    async def _mail_disabled(self, user: User) -> None:
        """A reset link would be a way around the passkeys, so there is none."""
        mailer = self._find_mailer()
        if mailer is None:
            return
        try:
            await mailer.send_security_notice(
                to_email=user.email,
                user_name=get_name_from_email(user.email, user.name) or "",
                notice=(
                    "Es wurde ein neues Passwort angefordert. Für dein Konto ist "
                    "die Anmeldung mit Passwort deaktiviert. Melde dich mit einem "
                    "Passkey an oder wende dich an einen Administrator."
                ),
            )
        except Exception:
            logger.exception("Security notice failed: user_id=%s", user.user_id)

    @staticmethod
    async def _is_reused(work: PasswordUnitOfWork, user_id: int, password: str) -> bool:
        hashes = await work.password_history.recent_hashes(user_id, _HISTORY_DEPTH)
        return await matches_any_password(hashes, password)

    async def _set_password(
        self, work: PasswordUnitOfWork, user: User, password: str, reason: str
    ) -> None:
        # Hashed once: the history holds the same hash as the user.
        password_hash = await hash_password(password)
        await work.users.save(user.model_copy(update={"needs_password_reset": False}))
        await work.users.set_password(user.user_id, password_hash)
        await work.password_history.add(
            user.user_id, password_hash, reason, self._clock()
        )
        # A stolen session or an older reset link must not outlive the change.
        await work.sessions.remove_all(user.user_id)
        await work.reset_tokens.use_all(user.user_id)
