"""Cross-device approval of a single sign-in attempt."""

import hashlib
import hmac
import secrets
from collections.abc import Callable, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Final, Literal, Protocol
from urllib.parse import urlencode

from appkit_auth.clock import Clock
from appkit_auth.login.domain import LoginOutcome, LoginResult
from appkit_auth.login.services import CredentialStore, LoginService
from appkit_auth.login.throttle import LoginThrottle
from appkit_auth.sessions import SessionAdder, SessionIssuer
from appkit_auth.users import User

APPROVAL_PATH: Final = "/api/auth/login-approval"
_CODE_ATTEMPTS: Final = 5

type ApprovalMethod = Literal["passkey", "password"]
type ApprovalStatus = Literal["pending", "expired", "passkey", "password"]


@dataclass(frozen=True, slots=True)
class EmailLoginRequest:
    request_id: str
    token: str = field(repr=False)
    code: str = field(repr=False)
    expires_at: datetime
    rate_limited: bool = False


@dataclass(frozen=True, slots=True)
class BrowserApproval:
    user_id: int | None
    method: ApprovalMethod | None


class EmailLoginAttempts(Protocol):
    async def add(
        self,
        request_id: str,
        browser_hash: str,
        token_hash: str,
        code_mac: str,
        expires_at: datetime,
        attempts_left: int,
    ) -> None: ...

    async def discard_expired(self, now: datetime) -> None: ...

    async def attach_user(
        self, request_id: str, token_hash: str, user_id: int, now: datetime
    ) -> bool: ...

    async def count_code_attempt(
        self, token_hash: str, now: datetime
    ) -> tuple[int, str] | None: ...

    async def approve(
        self, token_hash: str, method: ApprovalMethod, now: datetime
    ) -> bool: ...

    async def browser_approval(
        self, request_id: str, browser_hash: str, now: datetime
    ) -> BrowserApproval | None: ...

    async def cancel_pending(
        self, request_id: str, browser_hash: str, now: datetime
    ) -> bool: ...

    async def consume(
        self, request_id: str, browser_hash: str, now: datetime, method: ApprovalMethod
    ) -> int | None: ...


class ApprovalUsers(CredentialStore, Protocol):
    async def find(self, user_id: int) -> User | None: ...

    async def find_for_update(self, user_id: int) -> User | None: ...


class ApprovalPasskeys(Protocol):
    async def list_for_user(self, user_id: int) -> Sequence[object]: ...


class ApprovalWork(Protocol):
    @property
    def email_login_attempts(self) -> EmailLoginAttempts: ...

    @property
    def users(self) -> ApprovalUsers: ...

    @property
    def sessions(self) -> SessionAdder: ...

    @property
    def passkeys(self) -> ApprovalPasskeys: ...


class ApprovalMailer(Protocol):
    async def send_login_approval(
        self,
        to_email: str,
        *,
        passkey_url: str,
        password_url: str,
        timeout_minutes: int,
    ) -> bool: ...


class EmailLoginApproval:
    def __init__(
        self,
        work: Callable[[], AbstractAsyncContextManager[ApprovalWork]],
        clock: Clock,
        throttle: LoginThrottle,
        login: LoginService,
        sessions: SessionIssuer,
        mailer: Callable[[], ApprovalMailer | None],
        approval_url: str,
        *,
        timeout_minutes: int,
        passkeys_enabled: bool,
    ) -> None:
        self._work = work
        self._clock = clock
        self._throttle = throttle
        self._login = login
        self._sessions = sessions
        self._mailer = mailer
        self._approval_url = approval_url
        self._timeout_minutes = timeout_minutes
        self._passkeys_enabled = passkeys_enabled

    async def begin(
        self, email: str, browser: str, client: str
    ) -> EmailLoginRequest | None:
        """Create the same pending record for every address, before looking it up."""
        email = email.strip().lower()
        if not browser or not email or len(email) > 200:
            return None
        limited = await self._throttle.begin_attempt(
            f"approval:{email}", f"approval:{client or 'unknown'}"
        )
        now = self._clock()
        request = EmailLoginRequest(
            request_id=secrets.token_urlsafe(24),
            token=secrets.token_urlsafe(32),
            code=f"{secrets.randbelow(10**8):08d}",
            expires_at=now + timedelta(minutes=self._timeout_minutes),
            rate_limited=bool(limited),
        )
        if request.rate_limited:
            return request
        async with self._work() as work:
            await work.email_login_attempts.discard_expired(now)
            await work.email_login_attempts.add(
                request.request_id,
                _digest(browser),
                _digest(request.token),
                _code_mac(request.token, request.code),
                request.expires_at,
                _CODE_ATTEMPTS,
            )
        return request

    async def deliver(self, request: EmailLoginRequest, email: str) -> None:
        """Find the account and send mail independently of the public start response."""
        mailer = self._mailer()
        if mailer is None or request.rate_limited:
            return
        async with self._work() as work:
            user = await work.users.find_by_email(email.strip().lower())
            if user is None or not _eligible(user):
                return
            password = await self._password_available(work, user)
            passkey = await self._passkey_available(work, user)
            if not (passkey or password):
                return
            if not await work.email_login_attempts.attach_user(
                request.request_id, _digest(request.token), user.user_id, self._clock()
            ):
                return
        await mailer.send_login_approval(
            user.email,
            passkey_url=self._link(request.token, "passkey") if passkey else "",
            password_url=self._link(request.token, "password") if password else "",
            timeout_minutes=self._timeout_minutes,
        )

    def _link(self, token: str, method: ApprovalMethod) -> str:
        # Fragments stay out of web server access logs and HTTP referrers.
        return f"{self._approval_url}#{urlencode({'token': token, 'method': method})}"

    async def approve(self, token: str, code: str, method: ApprovalMethod) -> bool:
        """Consume the email action only after the pairing code matches."""
        digest = _digest(token)
        async with self._work() as work:
            attempt = await work.email_login_attempts.count_code_attempt(
                digest, self._clock()
            )
            if attempt is None:
                return False
            user_id, code_mac = attempt
            if not hmac.compare_digest(code_mac, _code_mac(token, code)):
                return False
            user = await work.users.find(user_id)
            if not await self._allowed(work, user, method):
                return False
            return await work.email_login_attempts.approve(
                digest, method, self._clock()
            )

    async def status(self, request_id: str, browser: str) -> ApprovalStatus:
        async with self._work() as work:
            approval = await work.email_login_attempts.browser_approval(
                request_id, _digest(browser), self._clock()
            )
            if approval is None:
                return "expired"
            if approval.method is None:
                return "pending"
            user = await work.users.find(approval.user_id) if approval.user_id else None
            return (
                approval.method
                if await self._allowed(work, user, approval.method)
                else "expired"
            )

    async def login_password(
        self, request_id: str, browser: str, password: str, client: str = ""
    ) -> LoginResult:
        refused = LoginResult(LoginOutcome.INVALID_CREDENTIALS)
        browser_hash = _digest(browser)
        async with self._work() as work:
            approval = await work.email_login_attempts.browser_approval(
                request_id, browser_hash, self._clock()
            )
            if (
                approval is None
                or approval.method != "password"
                or not approval.user_id
            ):
                return refused
            user = await work.users.find(approval.user_id)
            if user is None or not _eligible(user) or user.passkey_only:
                return refused
            stored_password = await work.users.password_hash(user.user_id)
            if not stored_password:
                return refused

        result = await self._login.authenticate(user.email, password, client)
        if result.user is None:
            return result
        if result.user.user_id != user.user_id:
            return refused
        async with self._work() as work:
            current = await work.users.find_for_update(user.user_id)
            if current is None or not _eligible(current) or current.passkey_only:
                return refused
            if await work.users.password_hash(current.user_id) != stored_password:
                return refused
            claimed = await work.email_login_attempts.consume(
                request_id, browser_hash, self._clock(), "password"
            )
            if claimed != current.user_id:
                return refused
            if result.outcome is LoginOutcome.SUCCESS:
                return replace(
                    result, session=await self._sessions.issue(work.sessions, current)
                )
            return result

    async def cancel_pending(self, request_id: str, browser: str) -> bool:
        """Invalidate a waiting link if the recipient has not approved it."""
        async with self._work() as work:
            return await work.email_login_attempts.cancel_pending(
                request_id, _digest(browser), self._clock()
            )

    async def claim_passkey(self, request_id: str, browser: str) -> int | None:
        """Bind the subsequent verified passkey assertion to the approved account."""
        async with self._work() as work:
            return await work.email_login_attempts.consume(
                request_id, _digest(browser), self._clock(), "passkey"
            )

    async def _allowed(
        self, work: ApprovalWork, user: User | None, method: ApprovalMethod
    ) -> bool:
        if user is None or not _eligible(user):
            return False
        if method == "passkey":
            return await self._passkey_available(work, user)
        return method == "password" and await self._password_available(work, user)

    async def _passkey_available(self, work: ApprovalWork, user: User) -> bool:
        return self._passkeys_enabled and bool(
            await work.passkeys.list_for_user(user.user_id)
        )

    @staticmethod
    async def _password_available(work: ApprovalWork, user: User) -> bool:
        return not user.passkey_only and bool(
            await work.users.password_hash(user.user_id)
        )


def _eligible(user: User) -> bool:
    return user.is_active and user.is_verified


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _code_mac(token: str, code: str) -> str:
    return hmac.digest(token.encode(), code.encode(), "sha256").hex()
