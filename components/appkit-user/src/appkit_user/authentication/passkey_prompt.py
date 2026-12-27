"""Suggests a passkey after a password login, and a review after a reset."""

import logging

import reflex as rx

from appkit_auth.configuration import get_auth_config
from appkit_auth.wiring import get_passkey_service
from appkit_user.authentication.decorators import is_authenticated
from appkit_user.authentication.states import LoginState, UserSession, app_storage_key

logger = logging.getLogger(__name__)


class PasskeyPromptState(rx.State):
    """What the dialog shows. ``kind`` is "", "enroll" or "review"."""

    kind: str = ""
    dismissed_for: str = rx.LocalStorage(
        name=app_storage_key("passkey_prompt_dismissed")
    )

    @rx.event
    @is_authenticated
    async def check(self) -> None:
        self.kind = ""
        if get_auth_config().passkeys is None:
            return
        session = await self.get_state(UserSession)
        login = await self.get_state(LoginState)
        user = session.user
        # Nothing to ask the database for on most pages.
        if not user or not (user.passkey_review or login.offer_passkey):
            return
        try:
            account = await get_passkey_service().account(
                session.session_cookie or session.auth_token
            )
        except Exception:
            logger.warning("Could not check the passkeys", exc_info=True)
            return
        if account.review:
            self.kind = "review"
        elif not account.passkeys and self.dismissed_for != str(user.user_id):
            self.kind = "enroll"

    @rx.event
    def close(self) -> None:
        """Hide the dialog. A review comes back until it is answered."""
        self.kind = ""

    @rx.event
    @is_authenticated
    async def dismiss(self) -> None:
        """Do not suggest a passkey to this user in this browser again."""
        session = await self.get_state(UserSession)
        self.dismissed_for = str(session.user.user_id) if session.user else ""
        self.kind = ""
