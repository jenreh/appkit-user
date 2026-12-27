"""The signed-in user's passkey controls on the profile page."""

from typing import Any

import reflex as rx
from reflex.event import EventSpec

from appkit_auth.configuration import get_auth_config
from appkit_auth.passkeys import PasskeyError, PasskeyInfo
from appkit_auth.passkeys.domain import password_removal_blocker
from appkit_auth.wiring import get_passkey_service
from appkit_user.authentication.decorators import is_authenticated
from appkit_user.authentication.passkey_browser import (
    browser_error,
    browser_script,
    signal_script,
)
from appkit_user.authentication.states import UserSession
from appkit_user.user_management.states.profile_states import ProfileState

_MESSAGES = {
    "reauthentication_required": (
        "Bitte melde dich ab und erneut an. Änderungen an der Anmeldung sind nur "
        "kurz nach dem Anmelden möglich."
    ),
    "last_passkey": (
        "Solange die Anmeldung mit Passwort deaktiviert ist, brauchst du eine "
        "Reserve: einen synchronisierten oder einen zweiten Passkey."
    ),
    "untested": "Melde dich zuerst einmal mit einem Passkey an.",
    "backup_required": (
        "Füge zuerst einen zweiten Passkey hinzu, damit du dich nicht aussperrst."
    ),
    "invalid_password": "Das Passwort erfüllt die Passwort-Richtlinie nicht.",  # noqa: S105 - betterleaks:allow
    "password_reused": "Dieses Passwort wurde bereits verwendet.",
}


def _message(error: Exception, fallback: str) -> str:
    """Why an action failed. Only fixed texts reach the page."""
    code = error.code if isinstance(error, PasskeyError) else ""
    return _MESSAGES.get(code, fallback)


class PasskeyProfileState(rx.State):
    passkeys: list[PasskeyInfo] = []
    passkey_name: str = ""
    edit_name: str = ""
    editing_id: int = 0
    error_message: str = ""
    is_loading: bool = False
    passkey_only: bool = False
    needs_review: bool = False
    _request_id: str = ""
    _registration_name: str = ""

    @rx.var
    def enabled(self) -> bool:
        return get_auth_config().passkeys is not None

    @rx.var
    def password_blocker(self) -> str:
        """Why the password can't be turned off yet, "" if it can."""
        code = password_removal_blocker(self.passkeys)
        return _MESSAGES[code] if code else ""

    @rx.event
    def set_passkey_name(self, value: str) -> None:
        self.passkey_name = value

    @rx.event
    def set_edit_name(self, value: str) -> None:
        self.edit_name = value

    @rx.event
    def edit_passkey(self, key_id: int, name: str) -> None:
        self.editing_id = key_id
        self.edit_name = name

    async def _token(self) -> str:
        session = await self.get_state(UserSession)
        return session.session_cookie or session.auth_token

    async def _refresh(self) -> None:
        account = await get_passkey_service().account(await self._token())
        self.passkeys = account.passkeys
        self.passkey_only = account.passkey_only
        self.needs_review = account.review

    async def _signal(self) -> EventSpec:
        """Let the passkey provider hide the passkeys that are gone."""
        accepted = await get_passkey_service().accepted_credentials(await self._token())
        return rx.call_script(signal_script("signalAllAcceptedCredentials", accepted))

    @rx.event
    @is_authenticated
    async def load_passkeys(self) -> EventSpec | None:
        self.passkeys = []
        if not self.enabled:
            return None
        try:
            await self._refresh()
            return await self._signal()
        except Exception:
            self.error_message = "Passkeys konnten nicht geladen werden."
        return None

    @rx.event
    @is_authenticated
    async def add_passkey(self) -> EventSpec | None:
        self.error_message = ""
        name = self.passkey_name.strip()
        if not name or len(name) > 100:
            self.error_message = "Bitte einen Namen mit höchstens 100 Zeichen eingeben."
            return None
        self.is_loading = True
        try:
            options = await get_passkey_service().begin_registration(
                await self._token(), self.router.session.client_token
            )
            self._request_id = options.request_id
            self._registration_name = name
            return rx.call_script(
                browser_script(options.options, "create"),
                callback=PasskeyProfileState.finish_add_passkey,
            )
        except Exception as error:
            self.is_loading = False
            self.error_message = _message(
                error, "Passkey konnte nicht hinzugefügt werden."
            )
            return rx.toast.error(self.error_message)

    @rx.event
    @is_authenticated
    async def finish_add_passkey(self, answer: dict[str, Any]) -> EventSpec | None:
        request_id, self._request_id = self._request_id, ""
        try:
            if "credential" not in answer:
                self.error_message = browser_error(answer)
                return None
            await get_passkey_service().complete_registration(
                await self._token(),
                self.router.session.client_token,
                request_id,
                answer["credential"],
                self._registration_name,
            )
            await self._refresh()
            self.passkey_name = ""
            self.error_message = ""
            return rx.toast.success("Passkey hinzugefügt.")
        except Exception as error:
            self.error_message = _message(
                error, "Passkey konnte nicht hinzugefügt werden."
            )
            return rx.toast.error(self.error_message)
        finally:
            self.is_loading = False
            self._registration_name = ""

    @rx.event
    @is_authenticated
    async def rename_passkey(self) -> EventSpec | None:
        self.is_loading = True
        try:
            await get_passkey_service().rename(
                await self._token(), self.editing_id, self.edit_name
            )
            await self._refresh()
            self.editing_id = 0
            self.edit_name = ""
            self.error_message = ""
            return rx.toast.success("Passkey umbenannt.")
        except Exception:
            self.error_message = "Passkey konnte nicht umbenannt werden."
            return None
        finally:
            self.is_loading = False

    @rx.event
    @is_authenticated
    async def delete_passkey(self, key_id: int) -> list[EventSpec] | None:
        self.is_loading = True
        try:
            await get_passkey_service().delete(await self._token(), key_id)
            await self._refresh()
            self.error_message = ""
            return [rx.toast.success("Passkey gelöscht."), await self._signal()]
        except Exception as error:
            self.error_message = _message(
                error, "Passkey konnte nicht gelöscht werden."
            )
            return None
        finally:
            self.is_loading = False

    async def _change(
        self, action: str, *args: str, success: str, failure: str
    ) -> EventSpec:
        """Run an action of the passkey service and reload what it changed."""
        self.is_loading = True
        try:
            await getattr(get_passkey_service(), action)(await self._token(), *args)
            await self._refresh()
            self.error_message = ""
            return rx.toast.success(success)
        except Exception as error:
            self.error_message = _message(error, failure)
            return rx.toast.error(self.error_message)
        finally:
            self.is_loading = False

    @rx.event
    @is_authenticated
    async def delete_all_passkeys(self) -> EventSpec | list[EventSpec]:
        toast = await self._change(
            "delete_all",
            success="Alle Passkeys wurden entfernt.",
            failure="Die Passkeys konnten nicht entfernt werden.",
        )
        if self.error_message:
            return toast
        return [toast, await self._signal()]

    @rx.event
    @is_authenticated
    async def keep_passkeys(self) -> EventSpec:
        return await self._change(
            "keep_passkeys",
            success="Deine Passkeys bleiben erhalten.",
            failure="Die Bestätigung konnte nicht gespeichert werden.",
        )

    @rx.event
    @is_authenticated
    async def disable_password(self) -> EventSpec:
        return await self._change(
            "disable_password",
            success="Die Anmeldung mit Passwort ist deaktiviert.",
            failure="Die Anmeldung mit Passwort konnte nicht deaktiviert werden.",
        )

    @rx.event
    @is_authenticated
    async def enable_password(self, form_data: dict) -> EventSpec | list[EventSpec]:
        new_password = str(form_data.get("new_password", ""))
        if new_password != form_data.get("confirm_password"):
            self.error_message = "Die Passwörter stimmen nicht überein."
            return rx.toast.error(self.error_message)
        toast = await self._change(
            "enable_password",
            new_password,
            success="Die Anmeldung mit Passwort ist wieder aktiv.",
            failure="Das Passwort konnte nicht gespeichert werden.",
        )
        # The typed password stays after a failure, so that it can be corrected.
        if self.error_message:
            return toast
        return [toast, ProfileState.clear_password_fields]
