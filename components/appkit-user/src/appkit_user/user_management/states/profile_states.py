import logging

import reflex as rx

from appkit_auth.passwords import ChangePasswordOutcome, broken_rules
from appkit_auth.users.password_policy import (
    MIN_PASSWORD_LENGTH,
    PASSWORD_MISMATCH_MESSAGE,
    calculate_password_strength,
)
from appkit_auth.wiring import get_password_reset_service
from appkit_user.authentication.states import UserSession

logger = logging.getLogger(__name__)

_CHANGE_PASSWORD_ERRORS: dict[ChangePasswordOutcome, str] = {
    ChangePasswordOutcome.INCORRECT_CURRENT_PASSWORD: "Incorrect current password",
    ChangePasswordOutcome.PASSWORD_REUSED: (
        "This password was used before. Please choose a different one."
    ),
    ChangePasswordOutcome.USER_NOT_FOUND: "User not found",
    ChangePasswordOutcome.INVALID_PASSWORD: "Password does not meet the requirements",
}


class ProfileState(rx.State):
    new_password: str = ""
    confirm_password: str = ""
    current_password: str = ""
    password_error: str = ""
    name: str = ""

    # Strength meter example
    strength_value: int = 0
    has_length: bool = False
    has_upper: bool = False
    has_lower: bool = False
    has_digit: bool = False
    has_special: bool = False

    @rx.event
    def set_new_password(self, value: str) -> None:
        """Set password and calculate strength."""
        self.new_password = value
        result = calculate_password_strength(value)
        self.has_length = result.has_length
        self.has_upper = result.has_upper
        self.has_lower = result.has_lower
        self.has_digit = result.has_digit
        self.has_special = result.has_special
        self.strength_value = result.strength

    def set_name(self, name: str) -> None:
        self.name = name

    @rx.event
    def set_confirm_password(self, password: str) -> None:
        self.confirm_password = password
        if self.new_password != password:
            self.password_error = PASSWORD_MISMATCH_MESSAGE
        else:
            self.password_error = ""

    @rx.event
    def set_current_password(self, password: str) -> None:
        self.current_password = password

    @rx.event
    def clear_password_fields(self) -> None:
        """Empty the new password and its meter."""
        self._clear_new_password()

    def _clear_new_password(self) -> None:
        self.set_new_password("")  # type: ignore[operator]  # rx.event invoked directly
        self.confirm_password = ""
        self.password_error = ""

    @rx.event
    async def handle_password_update(self) -> rx.event.EventSpec:
        """Change the signed-in user's password.

        Delegates to :class:`PasswordResetService` so this path enforces the
        same policy as the emailed-reset flow: complexity rules, the password
        reuse check, a history entry, and revocation of existing sessions.
        """
        if broken_rules(self.new_password):
            return rx.toast.error(
                "Password must meet the following criteria: "
                f"At least {MIN_PASSWORD_LENGTH} characters, "
                "one UPPERCASE letter, "
                "one lowercase letter, "
                "1 number, "
                "one special! character",
                position="top-right",
            )

        if self.new_password != self.confirm_password:
            return rx.toast.error("New passwords do not match", position="top-right")

        user_session = await self.get_state(UserSession)

        try:
            outcome = await get_password_reset_service().change_password(
                user_session.user_id, self.current_password, self.new_password
            )
        except Exception:
            logger.exception("Password change failed")
            return rx.toast.error("Password could not be updated", position="top-right")

        if outcome is not ChangePasswordOutcome.SUCCESS:
            return rx.toast.error(
                _CHANGE_PASSWORD_ERRORS[outcome], position="top-right"
            )

        self.current_password = ""
        self._clear_new_password()

        return rx.toast.info(
            "Password updated successfully. Please sign in again.",
            position="top-right",
        )
