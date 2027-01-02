"""Passkey login and account management without framework or database imports."""

import hashlib
import json
import logging
import secrets
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from datetime import datetime, timedelta
from typing import Any, Final, Protocol

from appkit_auth.background import run_in_background
from appkit_auth.clock import Clock
from appkit_auth.hashing import hash_password, matches_any_password
from appkit_auth.login import LoginOutcome, LoginResult, LoginThrottle
from appkit_auth.passkeys.domain import (
    PasskeyAccount,
    PasskeyError,
    PasskeyInfo,
    PasskeyOptions,
    PendingPasskey,
    StoredPasskey,
    has_backup,
    password_removal_blocker,
)
from appkit_auth.passwords import PasswordResetType, ResetTokenAdder, ResetTokenIssuer
from appkit_auth.sessions import (
    SessionAdder,
    SessionIssuer,
    StoredSession,
    is_refresh_token,
)
from appkit_auth.users import User, get_name_from_email
from appkit_auth.users.password_policy import broken_rules

logger = logging.getLogger(__name__)

# How long after a sign-in the ways to sign in can be changed. A stolen, older
# session can't add a passkey of its own.
_RECENT: Final = timedelta(minutes=10)
_HISTORY_DEPTH: Final = 6


class PasskeyStore(Protocol):
    async def handle(self, user_id: int) -> bytes: ...
    async def list_for_user(self, user_id: int) -> list[StoredPasskey]: ...
    async def find_credential(self, credential_id: bytes) -> StoredPasskey | None: ...
    async def add(
        self, user_id: int, name: str, values: dict[str, Any]
    ) -> StoredPasskey: ...
    async def record_use(
        self, stored: StoredPasskey, count: int, backed_up: bool, now: datetime
    ) -> bool: ...
    async def rename(self, user_id: int, key_id: int, name: str) -> bool: ...
    async def remove(self, user_id: int, key_id: int) -> bool: ...


class ChallengeStore(Protocol):
    async def add(self, pending: PendingPasskey) -> None: ...
    async def consume(
        self, request_id: str, operation: str, browser: str, session: str, now: datetime
    ) -> PendingPasskey | None: ...
    async def remove_expired(self, now: datetime) -> None: ...


class UserStore(Protocol):
    async def find(self, user_id: int) -> User | None: ...
    async def save(self, user: User) -> User: ...
    async def record_login(self, user_id: int, at: datetime) -> None: ...
    async def set_password(self, user_id: int, password_hash: str) -> None: ...
    async def clear_password(self, user_id: int) -> None: ...


class PasskeySessions(SessionAdder, Protocol):
    async def find(self, token: str, user_id: int = 0) -> StoredSession | None: ...
    async def remove_others(self, user_id: int, session_id: int) -> None: ...


class ResetTokens(ResetTokenAdder, Protocol):
    async def use_all(self, user_id: int) -> None: ...


class PasswordHistory(Protocol):
    async def recent_hashes(self, user_id: int, limit: int) -> list[str]: ...
    async def add(
        self, user_id: int, password_hash: str, reason: str, changed_at: datetime
    ) -> None: ...


class NoticeMailer(Protocol):
    async def send_security_notice(
        self, to_email: str, user_name: str, notice: str
    ) -> bool: ...


class PasskeyWork(Protocol):
    @property
    def passkeys(self) -> PasskeyStore: ...
    @property
    def passkey_challenges(self) -> ChallengeStore: ...
    @property
    def sessions(self) -> PasskeySessions: ...
    @property
    def users(self) -> UserStore: ...
    @property
    def reset_tokens(self) -> ResetTokens: ...
    @property
    def password_history(self) -> PasswordHistory: ...


class WebAuthnPort(Protocol):
    def registration_options(
        self,
        user: User,
        handle: bytes,
        credentials: list[StoredPasskey],
        challenge: bytes,
    ) -> dict[str, Any]: ...
    def login_options(self, challenge: bytes) -> dict[str, Any]: ...
    def accepted_credentials(
        self, handle: bytes, credentials: list[StoredPasskey]
    ) -> dict[str, Any]: ...
    def register(
        self, credential: dict[str, Any], challenge: bytes
    ) -> dict[str, Any]: ...
    def authenticate(
        self,
        credential: dict[str, Any],
        challenge: bytes,
        stored: StoredPasskey,
        handle: bytes,
    ) -> tuple[int, bool]: ...
    def credential_id(self, credential: dict[str, Any]) -> bytes: ...


class PasskeyService:
    def __init__(
        self,
        unit_of_work: Callable[[], AbstractAsyncContextManager[PasskeyWork]],
        webauthn: WebAuthnPort,
        sessions: SessionIssuer,
        resets: ResetTokenIssuer,
        throttle: LoginThrottle,
        clock: Clock,
        lifetime: timedelta,
        *,
        options_throttle: LoginThrottle,
        find_mailer: Callable[[], NoticeMailer | None],
        signal_unknown: bool,
    ) -> None:
        self._work = unit_of_work
        self._webauthn = webauthn
        self._sessions = sessions
        self._resets = resets
        self._throttle = throttle
        self._clock = clock
        self._lifetime = lifetime
        self._options_throttle = options_throttle
        self._find_mailer = find_mailer
        # The error code tells the browser to remove the passkey.
        self._unknown_code = (
            "unknown_credential" if signal_unknown else "invalid_credential"
        )

    async def begin_registration(self, token: str, browser: str) -> PasskeyOptions:
        async with self._work() as work:
            user, _ = await self._recent(work, token)
            handle = await work.passkeys.handle(user.user_id)
            existing = await work.passkeys.list_for_user(user.user_id)
            pending = self._pending("register", browser, token, user.user_id)
            options = self._webauthn.registration_options(
                user, handle, existing, pending.challenge
            )
            await work.passkey_challenges.remove_expired(self._clock())
            await work.passkey_challenges.add(pending)
        return PasskeyOptions(request_id=pending.request_id, options=options)

    async def complete_registration(
        self,
        token: str,
        browser: str,
        request_id: str,
        credential: dict[str, Any],
        name: str,
    ) -> PasskeyInfo:
        pending = await self._consume(request_id, "register", browser, token)
        self._bounded(credential)
        name = self._name(name)
        verified = self._webauthn.register(credential, pending.challenge)
        async with self._work() as work:
            user = await self._current(work, token)
            if pending.user_id != user.user_id:
                raise PasskeyError
            stored = await work.passkeys.add(user.user_id, name, verified)
        self._notify(user, "Ein neuer Passkey wurde zu deinem Konto hinzugefügt.")
        return self._info(stored)

    async def list_passkeys(self, token: str) -> list[PasskeyInfo]:
        async with self._work() as work:
            user = await self._current(work, token)
            return [
                self._info(key)
                for key in await work.passkeys.list_for_user(user.user_id)
            ]

    async def accepted_credentials(self, token: str) -> dict[str, Any]:
        """What the browser needs to hide the user's deleted passkeys."""
        async with self._work() as work:
            user = await self._current(work, token)
            handle = await work.passkeys.handle(user.user_id)
            keys = await work.passkeys.list_for_user(user.user_id)
        return self._webauthn.accepted_credentials(handle, keys)

    async def rename(self, token: str, key_id: int, name: str) -> None:
        name = self._name(name)
        async with self._work() as work:
            user = await self._current(work, token)
            if not await work.passkeys.rename(user.user_id, key_id, name):
                raise PasskeyError("not_found")

    async def account(self, token: str) -> PasskeyAccount:
        async with self._work() as work:
            user = await self._current(work, token)
            keys = await work.passkeys.list_for_user(user.user_id)
        return PasskeyAccount(
            passkeys=[self._info(key) for key in keys],
            passkey_only=user.passkey_only,
            review=user.passkey_review and bool(keys),
        )

    async def delete(self, token: str, key_id: int) -> None:
        async with self._work() as work:
            user, _ = await self._recent(work, token)
            keys = await work.passkeys.list_for_user(user.user_id)
            remaining = [key for key in keys if key.id != key_id]
            if len(remaining) == len(keys):
                raise PasskeyError("not_found")
            if user.passkey_only and not has_backup(remaining):
                raise PasskeyError("last_passkey")
            if not await work.passkeys.remove(user.user_id, key_id):
                raise PasskeyError("not_found")
        self._notify(user, "Ein Passkey wurde von deinem Konto entfernt.")

    async def delete_all(self, token: str) -> None:
        """Remove every passkey, e.g. when the account was in wrong hands."""
        async with self._work() as work:
            user, _ = await self._recent(work, token)
            if user.passkey_only:
                raise PasskeyError("last_passkey")
            for key in await work.passkeys.list_for_user(user.user_id):
                await work.passkeys.remove(user.user_id, key.id)
            await work.users.save(user.model_copy(update={"passkey_review": False}))
        self._notify(user, "Alle Passkeys wurden von deinem Konto entfernt.")

    async def keep_passkeys(self, token: str) -> None:
        """The user has reviewed the passkeys after a password reset."""
        async with self._work() as work:
            user = await self._current(work, token)
            await work.users.save(user.model_copy(update={"passkey_review": False}))

    async def disable_password(self, token: str) -> None:
        """Sign in with passkeys only, and end all other sessions."""
        async with self._work() as work:
            user, session = await self._recent(work, token)
            keys = await work.passkeys.list_for_user(user.user_id)
            if blocker := password_removal_blocker(keys):
                raise PasskeyError(blocker)
            await work.users.save(user.model_copy(update={"passkey_only": True}))
            await work.users.clear_password(user.user_id)
            await work.reset_tokens.use_all(user.user_id)
            await work.sessions.remove_others(user.user_id, session.session_id)
        self._notify(user, "Die Anmeldung mit Passwort wurde deaktiviert.")

    async def enable_password(self, token: str, new_password: str) -> None:
        if broken_rules(new_password):
            raise PasskeyError("invalid_password")
        async with self._work() as work:
            user, _ = await self._recent(work, token)
            history = await work.password_history.recent_hashes(
                user.user_id, _HISTORY_DEPTH
            )
            if await matches_any_password(history, new_password):
                raise PasskeyError("password_reused")
            password_hash = await hash_password(new_password)
            await work.users.save(user.model_copy(update={"passkey_only": False}))
            await work.users.set_password(user.user_id, password_hash)
            await work.password_history.add(
                user.user_id,
                password_hash,
                PasswordResetType.USER_INITIATED,
                self._clock(),
            )
        self._notify(user, "Die Anmeldung mit Passwort wurde wieder aktiviert.")

    async def begin_login(self, browser: str, client: str = "") -> PasskeyOptions:
        # Login pages ask on load, so this has its own, much higher limit.
        retry = await self._options_throttle.begin_attempt(
            None, f"passkey-options:{client or 'unknown'}"
        )
        if retry:
            raise PasskeyError("locked", retry)
        pending = self._pending("login", browser)
        async with self._work() as work:
            await work.passkey_challenges.remove_expired(self._clock())
            await work.passkey_challenges.add(pending)
        return PasskeyOptions(
            request_id=pending.request_id,
            options=self._webauthn.login_options(pending.challenge),
        )

    async def complete_login(
        self,
        request_id: str,
        browser: str,
        credential: dict[str, Any],
        client: str = "",
        *,
        expected_user_id: int | None = None,
    ) -> LoginResult:
        pending = await self._consume(request_id, "login", browser)
        # Counted before the check and given back after a valid assertion. Only
        # answers to a real challenge count: pages ask for challenges on load.
        retry = await self._throttle.begin_attempt(None, client or "unknown")
        if retry:
            raise PasskeyError("locked", retry)
        self._bounded(credential)
        credential_id = self._webauthn.credential_id(credential)
        async with self._work() as work:
            stored = await work.passkeys.find_credential(credential_id)
            if stored is None:
                raise PasskeyError(self._unknown_code)
            if expected_user_id is not None and stored.user_id != expected_user_id:
                raise PasskeyError
            handle = await work.passkeys.handle(stored.user_id)
        count, backed_up = self._webauthn.authenticate(
            credential, pending.challenge, stored, handle
        )
        async with self._work() as work:
            if not await work.passkeys.record_use(
                stored, count, backed_up, self._clock()
            ):
                raise PasskeyError
            user = await work.users.find(stored.user_id)
            result = await self._login_result(work, user)
        await self._throttle.forgive(None, client or "unknown")
        return result

    async def _login_result(self, work: PasskeyWork, user: User | None) -> LoginResult:
        if user is None:
            raise PasskeyError
        if not user.is_active:
            return LoginResult(LoginOutcome.INACTIVE)
        if not user.is_verified:
            return LoginResult(LoginOutcome.NOT_VERIFIED)
        if user.needs_password_reset:
            token = await self._resets.issue(
                work.reset_tokens, user, PasswordResetType.ADMIN_FORCED
            )
            return LoginResult(
                LoginOutcome.PASSWORD_RESET_REQUIRED, user=user, reset_token=token
            )
        await work.users.record_login(user.user_id, self._clock())
        session = await self._sessions.issue(work.sessions, user)
        return LoginResult(LoginOutcome.SUCCESS, user=user, session=session)

    async def _current(self, work: PasskeyWork, token: str) -> User:
        user, _ = await self._checked(work, token)
        return user

    async def _recent(
        self, work: PasskeyWork, token: str
    ) -> tuple[User, StoredSession]:
        user, session = await self._checked(work, token)
        if not session.signed_in_within(_RECENT, self._clock()):
            raise PasskeyError("reauthentication_required")
        return user, session

    async def _checked(
        self, work: PasskeyWork, token: str
    ) -> tuple[User, StoredSession]:
        if not token or is_refresh_token(token):
            raise PasskeyError("not_authenticated")
        stored = await work.sessions.find(token)
        result = stored.check(self._clock()) if stored else None
        if result is None or not result.is_valid or result.user is None:
            raise PasskeyError("not_authenticated")
        user = result.user
        if not user.is_verified or user.needs_password_reset:
            raise PasskeyError("permission_denied")
        return user, stored

    def _notify(self, user: User, notice: str) -> None:
        """Tell the user about a change. It works without an email provider."""
        run_in_background(self._mail(user, notice))

    async def _mail(self, user: User, notice: str) -> None:
        mailer = self._find_mailer()
        if mailer is None:
            return
        try:
            await mailer.send_security_notice(
                to_email=user.email,
                user_name=get_name_from_email(user.email, user.name) or "",
                notice=notice,
            )
        except Exception:
            logger.exception("Security notice failed: user_id=%s", user.user_id)

    def _pending(
        self, operation: str, browser: str, token: str = "", user_id: int | None = None
    ) -> PendingPasskey:
        if not browser:
            raise PasskeyError
        return PendingPasskey(
            request_id=secrets.token_urlsafe(32),
            challenge=secrets.token_bytes(32),
            operation=operation,
            browser=self._digest(browser),
            session=self._digest(token),
            user_id=user_id,
            expires_at=self._clock() + self._lifetime,
        )

    async def _consume(
        self, request_id: str, operation: str, browser: str, token: str = ""
    ) -> PendingPasskey:
        # This transaction commits before verification, including failed attempts.
        async with self._work() as work:
            pending = await work.passkey_challenges.consume(
                request_id,
                operation,
                self._digest(browser),
                self._digest(token),
                self._clock(),
            )
        if pending is None:
            raise PasskeyError
        return pending

    @staticmethod
    def _digest(value: str) -> str:
        return hashlib.sha256(value.encode()).hexdigest()

    @staticmethod
    def _name(value: str) -> str:
        name = value.strip()
        if not name or len(name) > 100:
            raise PasskeyError("invalid_name")
        return name

    @staticmethod
    def _bounded(credential: dict[str, Any]) -> None:
        if len(json.dumps(credential)) > 65536:
            raise PasskeyError

    @staticmethod
    def _info(stored: StoredPasskey) -> PasskeyInfo:
        return PasskeyInfo.model_validate(
            stored.model_dump(include=set(PasskeyInfo.model_fields))
        )
