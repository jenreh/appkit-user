import asyncio
import logging
import secrets
from collections.abc import AsyncGenerator, Iterator
from datetime import UTC, datetime, timedelta
from math import ceil
from typing import Any, Final

import reflex as rx
from reflex.event import EventSpec
from reflex.state import BaseState

from appkit_auth.clock import utc_now
from appkit_auth.configuration import OAuthProvider, get_auth_config
from appkit_auth.login import LoginOutcome, LoginResult
from appkit_auth.oauth import OAuthLoginError, UnsupportedProviderError
from appkit_auth.passkeys import PasskeyError
from appkit_auth.public_path import safe_redirect_path
from appkit_auth.sessions import IssuedSession, SessionStatus, SessionValidationResult
from appkit_auth.users import User, is_pending_approval
from appkit_auth.wiring import (
    get_email_login_approval,
    get_login_service,
    get_oauth_login_service,
    get_passkey_service,
    get_session_service,
    get_session_validator,
)
from appkit_user.authentication.access import public_event
from appkit_user.authentication.passkey_browser import (
    browser_error,
    browser_script,
    signal_script,
)
from appkit_user.authentication.route_access import (
    LOGIN_ROUTE,
    app_route,
    welcome_route,
)
from appkit_user.configuration import get_user_config

logger = logging.getLogger(__name__)


def _session_monitor_interval() -> timedelta:
    """How long a validated session may be trusted without re-reading the DB."""
    return timedelta(seconds=get_user_config().session_monitor_interval_seconds)


PASSWORD_RESET_CONFIRM_ROUTE = "/password-reset/confirm"  # noqa: S105
# An open login page renews its passkey challenge for about an hour.
_AUTOFILL_ROUNDS: Final = 12
# Longer than any challenge lifetime, after which the browser answers itself.
_AUTOFILL_TIMEOUT_SECONDS: Final = 610
_EMAIL_RESEND_SECONDS: Final = 30
FORCED_RESET_MESSAGE = "Bitte vergeben Sie jetzt ein neues Passwort."


def _locked_message(retry_after: int) -> str:
    minutes = max(1, -(-retry_after // 60))
    return (
        "Zu viele fehlgeschlagene Anmeldeversuche. "
        f"Bitte versuchen Sie es in {minutes} Minute(n) erneut."
    )


def storage_key(name: str, prefix: str) -> str:
    """Local storage key of ``name`` for the app with ``prefix``."""
    return f"{prefix}{name}"


def app_storage_key(name: str) -> str:
    """Local storage key of ``name`` with this app's prefix."""
    return storage_key(name, _STORAGE_KEY_PREFIX)


_STORAGE_KEY_PREFIX: Final = get_user_config().effective_storage_key_prefix

AUTH_TOKEN_REFRESH_DELTA: Final = timedelta(
    minutes=get_user_config().auth_token_refresh_delta
)

SESSION_COOKIE_NAME: Final = get_user_config().effective_session_cookie_name
SESSION_COOKIE_SECURE: Final = get_user_config().session_cookie_secure

AUTH_TOKEN_LOCAL_STORAGE_KEY: Final = app_storage_key("_auth_token")
OAUTH_STATE_LOCAL_STORAGE_KEY: Final = app_storage_key("_oauth_state")
LOGIN_REDIRECT_LOCAL_STORAGE_KEY: Final = app_storage_key("login_redirect_to")

LOGOUT_ROUTE: Final = "/login"


def _substates_below(state: BaseState) -> Iterator[BaseState]:
    """Every loaded substate below ``state``, depth first."""
    for substate in state.substates.values():
        yield substate
        yield from _substates_below(substate)


# Fixed texts for the provider's ``?error=`` code (RFC 6749 4.1.2.1, OIDC Core
# 3.1.2.6). The raw value is request-controlled and must never reach the UI:
# Reflex decodes ``<reflex.Var>`` markers in toast text and can hang on them.
_OAUTH_ERROR_MESSAGES: Final[dict[str, str]] = {
    "access_denied": "Die Anmeldung wurde abgebrochen oder abgelehnt.",
    "consent_required": "Die Anmeldung erfordert Ihre Zustimmung beim Anbieter.",
    "login_required": "Bitte melden Sie sich beim Anbieter an.",
    "interaction_required": "Bitte schließen Sie die Anmeldung beim Anbieter ab.",
    "server_error": (
        "Beim Anbieter ist ein Fehler aufgetreten. "
        "Bitte versuchen Sie es später erneut."
    ),
    "temporarily_unavailable": (
        "Der Anmeldedienst ist vorübergehend nicht verfügbar. "
        "Bitte versuchen Sie es später erneut."
    ),
}
_OAUTH_ERROR_FALLBACK: Final = (
    "Anmeldung fehlgeschlagen. Bitte versuchen Sie es erneut."
)


def _oauth_error_message(code: str) -> str:
    """Fixed user-facing text for an OAuth ``error`` code; never echoes it."""
    return _OAUTH_ERROR_MESSAGES.get(code, _OAUTH_ERROR_FALLBACK)


class UserSession(rx.State):
    """Enhanced session state with client-side storage integration."""

    auth_token: str = rx.LocalStorage(name=AUTH_TOKEN_LOCAL_STORAGE_KEY)
    # MIRRORS auth_token rather than replacing it, so existing local-storage
    # sessions keep working and the cookie simply appears on the next login.
    # It carries the token on plain HTTP requests (page loads, REST/MCP) where
    # local storage is not readable. No max_age on purpose: this is a browser
    # session cookie, the DB `expires_at` is the real gate.
    session_cookie: str = rx.Cookie(
        name=SESSION_COOKIE_NAME,
        path="/",
        same_site="lax",
        secure=SESSION_COOKIE_SECURE or None,
    )
    passkey_preference: str = rx.Cookie(
        name=app_storage_key("prefer_passkey"),
        max_age=30 * 24 * 60 * 60,
        secure=SESSION_COOKIE_SECURE,
        same_site="lax",
    )

    user_id: int = 0
    user: User | None = None

    # How long a validated session may be trusted without re-reading the DB.
    # NOT the session's own expiry: caching until then would mean a revoked
    # session (admin force-logout, logout elsewhere, account deactivated) stayed
    # usable on an open socket for the whole session lifetime. Capping the cache
    # at the monitor interval keeps revocation latency at what the old clock
    # throttle gave (60 s) while still enforcing the timeout at the exact expiry
    # instant, because the DB stays authoritative once the cache lapses.
    _session_expires_at: datetime | None = None

    def _has_unexpired_cache(self) -> bool:
        """Whether a previously validated session is still known to be valid."""
        return (
            self._session_expires_at is not None
            and datetime.now(UTC) < self._session_expires_at
        )

    def _trust_session_until(self, expires_at: datetime | None) -> None:
        """Cache the session as valid, capped at the monitor interval.

        Args:
            expires_at: The session's own expiry, or None when unknown.
        """
        trust_until = datetime.now(UTC) + _session_monitor_interval()
        self._session_expires_at = (
            min(expires_at, trust_until) if expires_at is not None else trust_until
        )

    def _cache_session(self, result: SessionValidationResult) -> None:
        """Adopt a VALID validation result into this state."""
        if not result.is_valid or result.user is None:
            return
        # Reflex counts every assignment as a change, also one of an equal value.
        # ``authenticated_user`` would then read the session again after every
        # guarded event, although the guard has just done so.
        user = result.user
        if self.user != user or self.user_id != user.user_id:
            self.user = user
            self.user_id = user.user_id
        self._trust_session_until(result.expires_at)
        # Backfill the mirror for sessions created before the cookie existed.
        # Without this, everyone logged in at deploy time keeps a working
        # WebSocket session but gets 401s from every REST route and a 302 from
        # the page guard, because those transports can only read the cookie.
        if not self.session_cookie and self.auth_token:
            self.session_cookie = self.auth_token

    def _start_session(self, issued: IssuedSession) -> None:
        """Adopt a session that was just created."""
        self.auth_token = issued.token
        self.session_cookie = issued.token
        self.user = issued.user
        self.user_id = issued.user.user_id
        self._trust_session_until(issued.expires_at)

    @rx.var(cache=True, interval=AUTH_TOKEN_REFRESH_DELTA)
    async def authenticated_user(self) -> User | None:
        """The currently authenticated user, or None if not authenticated.

        This is a read-only check that does NOT prolong the session.

        Returns:
            The User instance if authenticated, None otherwise.
        """

        try:
            user = await get_session_service().current_user(
                self.auth_token, self.user_id
            )
        except Exception as e:
            logger.error("Could not read the session: %s", e)
            return None
        if user:
            self.user = user
            self.user_id = user.user_id
        return user

    @rx.var(cache=True, interval=AUTH_TOKEN_REFRESH_DELTA)
    async def is_authenticated(self) -> bool:
        """Whether the current user is authenticated.

        Returns:
            True if the authenticated user has a positive user ID, False otherwise.
        """
        user = await self.authenticated_user
        return user is not None

    @rx.event
    async def terminate_session(self) -> EventSpec | None:
        """Terminate the current session and clear storage."""
        logger.debug("Terminating session for user_id=%s", self.user_id)
        try:
            await get_session_service().revoke(self.auth_token, self.user_id)
        except Exception as e:
            # The browser has to forget the session even if the database fails.
            logger.error("Could not delete the session: %s", e)

        # Cleared explicitly *before* reset(): terminate_session is also invoked
        # on LoginState, and reset() skips vars inherited from a parent state —
        # so reset() alone would leave the cookie and the expiry cache behind.
        self.session_cookie = ""
        self._session_expires_at = None

        self._reset_keeping_browser_prefs()
        return rx.clear_session_storage()

    def _reset_keeping_browser_prefs(self) -> None:
        """``reset()``, but keep the browser storage of consumer substates.

        ``reset()`` walks every substate, and consumer pages keep their
        ``rx.LocalStorage`` UI preferences below ``UserSession``. Their defaults
        would reach the browser with the next delta and overwrite what the user
        chose. Those are per-browser settings, not credentials, so they
        survive; the login flow's own values in ``LoginState`` do not.
        """
        kept = [
            (state, name, getattr(state, name))
            for state in _substates_below(self)
            if not isinstance(state, LoginState)
            for name in state.base_vars
            if state._is_client_storage(name)  # noqa: SLF001 - Reflex has no public check
        ]
        preference = self.passkey_preference
        self.reset()
        self.passkey_preference = preference
        for state, name, value in kept:
            setattr(state, name, value)

    @rx.event
    async def prolong_session(self) -> None:
        """Prolong the current session by resetting the expiration time.

        Call this method ONLY on explicit user activity (form submissions,
        button clicks, etc.) to keep the session alive.

        **IMPORTANT**: This should NEVER be called from check_auth(),
        authenticated_user, is_authenticated, or any automatic mechanism.
        """
        try:
            expires_at = await get_session_service().prolong(
                self.auth_token, self.user_id
            )
        except Exception as e:
            logger.error("Could not prolong the session: %s", e)
            return
        if expires_at is not None:
            self._trust_session_until(expires_at)

    @rx.event
    @public_event
    async def clear_session_storage_token(self) -> EventSpec:
        """Clear the 'token' from browser session storage."""
        return rx.call_script("sessionStorage.removeItem('token')")


class LoginState(UserSession):
    """Simple authentication state."""

    redirect_to: str = rx.LocalStorage(name=LOGIN_REDIRECT_LOCAL_STORAGE_KEY)
    oauth_state: str = rx.LocalStorage(name=OAUTH_STATE_LOCAL_STORAGE_KEY)
    homepage: str = "/"
    login_route: str = LOGIN_ROUTE
    logout_route: str = LOGOUT_ROUTE
    is_loading: bool = False
    error_message: str = ""

    # Error messages for login status
    _LOGIN_ERROR_MESSAGES: dict[LoginOutcome, str] = {
        LoginOutcome.INVALID_CREDENTIALS: "Ungültiger Benutzername oder Passwort.",
        LoginOutcome.INACTIVE: (
            "Ihr Konto wurde deaktiviert. Bitte wenden Sie sich an einen Administrator."
        ),
        LoginOutcome.NOT_VERIFIED: (
            "Ihr Konto wurde noch nicht verifiziert. "
            "Bitte wenden Sie sich an einen Administrator."
        ),
    }

    @rx.var
    def enable_azure_oauth(self) -> bool:
        """Whether Azure OAuth is enabled."""
        return OAuthProvider.AZURE in get_oauth_login_service().enabled_providers()

    approval_step: str = ""
    approval_code: str = ""
    approval_resend_seconds: int = 0
    _approval_id: str = ""
    _approval_email: str = ""
    _approval_resend_at: datetime | None = None
    _approval_browser: str = ""
    _polling_approval: str = ""
    _suppressed_approval_until: datetime | None = None
    _passkey_for_approval: bool = False
    _passkey_request: str = ""
    offer_passkey: bool = False
    """Set by a password login, so that the app can suggest a passkey."""

    @rx.var
    def enable_passkeys(self) -> bool:
        return get_auth_config().passkeys is not None

    @rx.var
    def email_approval_enabled(self) -> bool:
        return get_auth_config().email_login_approval.enabled

    @rx.event(background=True)
    @public_event
    async def begin_email_approval(
        self, form_data: dict[str, Any], resend: bool = False
    ) -> AsyncGenerator[EventSpec]:
        service = get_email_login_approval()
        if service is None:
            return
        async with self:
            if resend:
                if (
                    self.approval_step != "pending"
                    or self._approval_resend_at is None
                    or utc_now() < self._approval_resend_at
                ):
                    return
                if (
                    self._suppressed_approval_until is None
                    and not await service.cancel_pending(
                        self._approval_id, self._approval_browser
                    )
                ):
                    # Approval or expiry won the race. Let its poll update the form.
                    return
                email = self._approval_email
            else:
                if self.approval_step == "pending":
                    return
                await self._prepare_login()
                email = str(form_data.get("username", ""))
            self.error_message = ""
            self._approval_browser = secrets.token_urlsafe(32)
            request = await service.begin(
                email,
                self._approval_browser,
                str(getattr(self.router.session, "client_ip", "") or ""),
            )
            if request is None:
                self.error_message = "Bitte geben Sie Ihre E-Mail-Adresse ein."
                return
            self._approval_id = request.request_id
            self._approval_email = email
            self._approval_resend_at = utc_now() + timedelta(
                seconds=_EMAIL_RESEND_SECONDS
            )
            self.approval_resend_seconds = _EMAIL_RESEND_SECONDS
            self._suppressed_approval_until = (
                request.expires_at if request.rate_limited else None
            )
            self.approval_step = "pending"
            self.approval_code = request.code
        yield rx.call_script("void window.appkitPasskeyRequest?.abort()")
        yield LoginState.poll_email_approval(request.request_id)
        # Keep the email token in this task, never in the persisted Reflex state.
        try:
            await service.deliver(request, email)
        except Exception:
            logger.warning("Could not deliver a sign-in approval email")

    @rx.event(background=True)
    @public_event
    async def poll_email_approval(self, request_id: str) -> AsyncGenerator[EventSpec]:
        service = get_email_login_approval()
        if service is None:
            return
        async with self:
            if (
                request_id != self._approval_id
                or self.approval_step != "pending"
                or self._polling_approval == request_id
            ):
                return
            self._polling_approval = request_id
            browser = self._approval_browser
            suppressed_until = self._suppressed_approval_until
            resend_at = self._approval_resend_at
            seconds = self.approval_resend_seconds
        try:
            while True:
                if suppressed_until is None:
                    step = await service.status(request_id, browser)
                else:
                    step = (
                        "pending" if datetime.now(UTC) < suppressed_until else "expired"
                    )
                if step != "pending":
                    break
                await asyncio.sleep(1 if seconds else 2)
                async with self:
                    if request_id != self._approval_id:
                        return
                    if resend_at is not None:
                        seconds = max(0, ceil((resend_at - utc_now()).total_seconds()))
                        self.approval_resend_seconds = seconds
            async with self:
                if request_id != self._approval_id:
                    return
                self.approval_step = step
                self.approval_code = ""
                self._clear_approval_resend()
            if step == "passkey":
                yield LoginState.login_with_passkey()
        finally:
            async with self:
                if self._polling_approval == request_id:
                    self._polling_approval = ""

    @rx.event
    @public_event
    def reset_email_approval(self) -> None:
        self.passkey_preference = ""
        self._clear_email_approval()

    def _clear_email_approval(self) -> None:
        self.error_message = ""
        self.approval_code = ""
        self.approval_step = ""
        self._approval_id = ""
        self._approval_browser = ""
        self._suppressed_approval_until = None
        self._clear_approval_resend()

    def _clear_approval_resend(self) -> None:
        self._approval_email = ""
        self._approval_resend_at = None
        self.approval_resend_seconds = 0

    @rx.event
    @public_event
    async def login_with_passkey(self) -> EventSpec | None:
        approved = self.approval_step == "passkey"
        if not approved:
            await self._prepare_login()
        self._passkey_for_approval = approved
        self.is_loading = True
        self.error_message = ""
        try:
            options = await get_passkey_service().begin_login(
                self.router.session.client_token,
                str(getattr(self.router.session, "client_ip", "") or ""),
            )
            self._passkey_request = options.request_id
            return rx.call_script(
                browser_script(options.options, "get"),
                callback=LoginState.finish_passkey_login,
            )
        except PasskeyError as error:
            self.error_message = (
                _locked_message(error.retry_after)
                if error.code == "locked"
                else browser_error({})
            )
        except Exception:
            self.error_message = browser_error({})
        self.is_loading = False
        return None

    @rx.event
    @public_event
    async def finish_passkey_login(self, answer: dict[str, Any]) -> list[EventSpec]:
        request_id, self._passkey_request = self._passkey_request, ""
        for_approval, self._passkey_for_approval = self._passkey_for_approval, False
        try:
            if "credential" not in answer:
                self.error_message = browser_error(answer)
                return []
            expected_user_id = None
            if for_approval:
                service = get_email_login_approval()
                if service is not None:
                    expected_user_id = await service.claim_passkey(
                        self._approval_id, self._approval_browser
                    )
                self._clear_email_approval()
                if expected_user_id is None:
                    self.error_message = "Die Bestätigung ist abgelaufen. Fordern Sie eine neue E-Mail an."
                    return []
            return await self._complete_passkey_login(
                request_id, answer["credential"], expected_user_id=expected_user_id
            )
        finally:
            self.is_loading = False

    @rx.event(background=True)
    @public_event
    async def offer_passkey_autofill(self) -> AsyncGenerator[EventSpec]:
        """Suggest saved passkeys in the email field of the login form.

        A background task, so that waiting for the user blocks no other event.
        """
        # The request stays in this task: a second task, e.g. from a form that
        # mounts again, must not take or clear the request of this one.
        answer: dict[str, Any] = {}
        request_id = ""
        for _ in range(_AUTOFILL_ROUNDS):
            async with self:
                pending = await self._begin_autofill()
            if pending is None:
                return
            request_id, script = pending
            try:
                answer = await rx.call_script(script, timeout=_AUTOFILL_TIMEOUT_SECONDS)
            except Exception:
                logger.debug("No answer to the passkey suggestion", exc_info=True)
                return
            if answer.get("error") != "expired":
                break
        async with self:
            events = await self._finish_autofill(request_id, answer)
        for event in events:
            yield event

    async def _begin_autofill(self) -> tuple[str, str] | None:
        """A request ID and the script that waits for a passkey, or None."""
        if get_auth_config().passkeys is None:
            return None
        try:
            options = await get_passkey_service().begin_login(
                self.router.session.client_token,
                str(getattr(self.router.session, "client_ip", "") or ""),
            )
        except PasskeyError:
            # The form works without suggestions, so nothing is shown.
            return None
        return options.request_id, browser_script(options.options, "autofill")

    async def _finish_autofill(
        self, request_id: str, answer: dict[str, Any]
    ) -> list[EventSpec]:
        """Sign in with the chosen passkey. A dismissed suggestion is no error."""
        if "credential" not in answer:
            return []
        try:
            await self._prepare_login()
        except Exception:
            logger.exception("Could not prepare the passkey login")
            return []
        return await self._complete_passkey_login(request_id, answer["credential"])

    async def _complete_passkey_login(
        self,
        request_id: str,
        credential: dict[str, Any],
        *,
        expected_user_id: int | None = None,
    ) -> list[EventSpec]:
        try:
            result = await get_passkey_service().complete_login(
                request_id,
                self.router.session.client_token,
                credential,
                str(getattr(self.router.session, "client_ip", "") or ""),
                expected_user_id=expected_user_id,
            )
            if expected_user_id is not None and result.session is not None:
                self.passkey_preference = "passkey"
            return self._answer_login(result)
        except PasskeyError as error:
            self.error_message = browser_error({})
            config = get_auth_config().passkeys
            if error.code != "unknown_credential" or config is None:
                return []
            signal = {
                "rpId": config.rp_id,
                "credentialId": str(credential["id"]),
            }
            return [rx.call_script(signal_script("signalUnknownCredential", signal))]
        except Exception:
            self.error_message = browser_error({})
            return []

    @rx.var
    def enable_github_oauth(self) -> bool:
        """Whether GitHub OAuth is enabled."""
        return OAuthProvider.GITHUB in get_oauth_login_service().enabled_providers()

    @rx.var
    def enable_google_oauth(self) -> bool:
        """Whether Google OAuth is enabled."""
        return OAuthProvider.GOOGLE in get_oauth_login_service().enabled_providers()

    @rx.var
    def enable_apple_oauth(self) -> bool:
        """Whether Apple OAuth is enabled."""
        return OAuthProvider.APPLE in get_oauth_login_service().enabled_providers()

    async def _prepare_login(self) -> str:
        """Prepare for login: save redirect, terminate old session. Returns redirect."""
        redirect_target = self.redirect_to
        # The clear-session-storage spec is dropped on purpose here: Reflex
        # keeps its client token in session storage, and wiping it mid-flow
        # would break the OAuth state lookup on the callback. A fresh session
        # is created moments later anyway.
        await self.terminate_session()  # type: ignore[operator]  # rx.event handler invoked directly
        if redirect_target and redirect_target != "/":
            self.redirect_to = redirect_target
        return redirect_target

    @rx.event
    @public_event
    async def login_with_password(self, form_data: dict) -> AsyncGenerator[EventSpec]:
        """Login with username and password."""
        self.is_loading = True
        self.error_message = ""
        self.offer_passkey = False

        try:
            client = str(getattr(self.router.session, "client_ip", "") or "")
            if get_auth_config().email_login_approval.enabled:
                service = get_email_login_approval()
                if service is None or self.approval_step != "password":
                    self.error_message = (
                        "Bestätigen Sie Ihre Anmeldung zuerst per E-Mail."
                    )
                    return
                result = await service.login_password(
                    self._approval_id,
                    self._approval_browser,
                    str(form_data.get("password", "")),
                    client,
                )
                if (
                    result.session is not None
                    or result.outcome is LoginOutcome.PASSWORD_RESET_REQUIRED
                ):
                    self._clear_email_approval()
                elif (
                    await service.status(self._approval_id, self._approval_browser)
                    == "expired"
                ):
                    self.approval_step = "expired"
            else:
                await self._prepare_login()
                result = await get_login_service().login(
                    str(form_data["username"]),
                    form_data["password"],
                    client,
                )
            self.offer_passkey = result.session is not None
            for event in self._answer_login(result):
                yield event

        except Exception:
            logger.exception("Login failed")
            self.error_message = "Login fehlgeschlagen. Bitte versuchen Sie es erneut."
            yield rx.toast.error(self.error_message, position="top-right")
        finally:
            self.is_loading = False

    def _answer_login(self, result: LoginResult) -> list[EventSpec]:
        """Adopt the new session, or tell why there is none."""
        if result.session is not None:
            self._start_session(result.session)
            return [LoginState.redir()]  # type: ignore[operator, list-item]
        if result.outcome is LoginOutcome.PASSWORD_RESET_REQUIRED:
            return [
                rx.toast.info(FORCED_RESET_MESSAGE, position="top-right"),
                rx.redirect(
                    f"{PASSWORD_RESET_CONFIRM_ROUTE}?token={result.reset_token}"
                ),
            ]
        self.error_message = (
            _locked_message(result.retry_after)
            if result.outcome is LoginOutcome.LOCKED
            else self._LOGIN_ERROR_MESSAGES[result.outcome]
        )
        return [rx.toast.error(self.error_message, position="top-right")]

    @rx.event
    @public_event
    async def login_with_provider(self, provider_name: str) -> EventSpec | None:
        """Start OAuth login flow."""
        self.is_loading = True
        self.error_message = ""
        provider = str(getattr(provider_name, "value", provider_name))
        try:
            await self._prepare_login()
            request = await get_oauth_login_service().begin(
                provider, browser_id=self.router.session.client_token
            )
        except UnsupportedProviderError:
            self.is_loading = False
            # The name comes from the client, so only known ones are shown.
            shown = provider if provider in OAuthProvider else "?"
            self.error_message = f"Unknown provider: {shown}"
            return rx.toast.info(  # type: ignore[no-any-return]
                f"Der Anbieter {shown} wird nicht unterstützt.",
                position="top-right",
            )
        except Exception:
            logger.exception("Login with provider failed")
            self.error_message = "Login fehlgeschlagen. Bitte versuchen Sie es erneut."
            self.is_loading = False
            return None

        # Bind the state to this browser: the callback only accepts a state
        # that matches the value this user agent stored before redirecting.
        self.oauth_state = request.state
        return rx.redirect(request.url)

    @rx.event
    @public_event
    async def handle_oauth_callback(self, provider: str) -> AsyncGenerator[EventSpec]:
        """Generic OAuth callback handler."""
        try:
            params = self.router.url.query_parameters
            # The parameters hold the code and the state, so they are not logged.
            logger.debug("OAuth callback for %s", provider)

            error = params.get("error")
            if error:
                self.error_message = _oauth_error_message(error)
                yield rx.toast.error(self.error_message, position="top-right")
                return

            code, state = params.get("code"), params.get("state")
            if not code or not state:
                yield rx.toast.error(
                    "Missing code or state parameter", position="top-right"
                )
                return

            # The state works once, and only in the browser that started the login.
            expected_state = self.oauth_state
            self.oauth_state = ""
            login = await get_oauth_login_service().complete(
                provider, code, state, expected_state
            )
            self._start_session(login.session)
            yield LoginState.redir()

        except OAuthLoginError as error:
            yield rx.toast.error(str(error), position="top-right")
        except Exception:
            logger.exception("OAuth callback failed")
            yield rx.toast.error(
                "Anmeldung fehlgeschlagen. Bitte versuchen Sie es erneut.",
                position="top-right",
            )
        finally:
            self.is_loading = False

    @rx.event
    async def logout(self) -> list[EventSpec]:
        """Logout user and terminate session."""
        logger.info("Logout: user_id=%s", self.user_id)
        clear_storage = await self.terminate_session()  # type: ignore[operator]  # rx.event handler invoked directly

        # terminate_session() clears the browser's session storage; forward it
        # instead of dropping it, so the tab starts from a clean slate.
        events = [clear_storage] if clear_storage is not None else []
        events.append(rx.redirect(LOGOUT_ROUTE))
        return events

    @rx.event
    async def redir(self) -> EventSpec | None:
        """Redirect based on authentication status."""
        if not self.is_hydrated:
            return LoginState.redir()  # type: ignore[operator, no-any-return]

        path = app_route(self.router.url.path)
        is_auth = await self.is_authenticated

        logger.debug("Redir check: auth=%s, path=%s", is_auth, path)

        if not is_auth:
            if path == self.login_route:
                return None

            self.redirect_to = safe_redirect_path(path)
            return rx.redirect(self.login_route)

        if is_pending_approval(self.user):
            return self._redirect_pending(path)
        return self._redirect_authenticated(path)

    def _redirect_pending(self, path: str) -> EventSpec | None:
        """Awaiting admin approval: the welcome page is the only target."""
        self.redirect_to = ""
        target = welcome_route()
        return None if path == target else rx.redirect(target)

    def _redirect_authenticated(self, path: str) -> EventSpec | None:
        """Send an approved user to the remembered page, or home after login."""
        if self.redirect_to:
            # Sanitised again at the point of use: the stored value may predate
            # this check, or have been pushed back from the browser's own
            # local storage, which the user controls.
            target = safe_redirect_path(self.redirect_to)
            self.redirect_to = ""
            if target:
                return rx.redirect(target)

        if path == self.login_route or self._is_oauth_callback_path(path):
            return rx.redirect(self.homepage)

        return None

    @rx.event
    async def leave_welcome_if_approved(self) -> EventSpec | None:
        """Welcome page guard: send approved users home, anonymous ones to login.

        Validates against the database instead of the cached
        ``authenticated_user``, so an approval shows on the next page load.
        """
        token = self.session_cookie or self.auth_token
        result = await get_session_validator().validate(token, self.user_id)
        if not result.is_valid:
            return rx.redirect(self.login_route)
        self._cache_session(result)
        if is_pending_approval(result.user):
            return None
        return rx.redirect(self.homepage)

    @staticmethod
    def _is_oauth_callback_path(path: str) -> bool:
        """Check if path is an OAuth callback route."""
        normalized = path.rstrip("/")
        return normalized.startswith("/oauth/") and normalized.endswith("/callback")

    @rx.event
    async def check_auth(self) -> list[EventSpec] | None:
        """Page guard: redirect to login if session is invalid or expired.

        Still driven by ``session_monitor()``, which clicks the hidden trigger
        every ``session_monitor_interval_seconds`` to kick idle tabs.

        Returns:
            Events to run on denial, or None when the session is valid.
        """
        # A cached expiry that has not been reached yet is authoritative: no DB
        # round trip until the exact expiry instant.
        if self._has_unexpired_cache():
            return None

        logger.debug("Auth check for user_id=%s", self.user_id)
        result = await get_session_validator().validate(self.auth_token, self.user_id)

        if result.is_valid:
            self._cache_session(result)
            return None

        if result.status is SessionStatus.ERROR:
            # Fail closed: the session could not be validated, and rendering the
            # page anyway would let a database outage become an authorization
            # bypass. The session itself is left intact so the next monitor tick
            # can succeed.
            logger.error(
                "Auth check failed, denying access for user_id=%s", self.user_id
            )
            return [rx.redirect(self.login_route)]

        logger.debug("Session %s for user_id=%s", result.status.value, self.user_id)
        clear_storage = await self.terminate_session()  # type: ignore[operator]  # rx.event handler invoked directly
        redirect = await self.redir()  # type: ignore[operator]
        return [e for e in (clear_storage, redirect) if e is not None]
