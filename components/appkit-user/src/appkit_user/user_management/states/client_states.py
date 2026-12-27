"""Lets administrators manage the apps that sign in without a user."""

import logging
from collections.abc import AsyncGenerator
from typing import Any

import reflex as rx

from appkit_auth.clients import (
    Client,
    ClientCreate,
    ClientNotFoundError,
    ClientUpdate,
    NewSecret,
    UnknownPermissionError,
)
from appkit_auth.wiring import get_access_policy, get_client_service
from appkit_user.authentication.access import admin_state
from appkit_user.authentication.decorators import requires_admin

logger = logging.getLogger(__name__)

_PERMISSION_FIELD = "permission_"


def _error_toast(error: Exception) -> rx.event.EventSpec:
    """The message for the admin."""
    match error:
        case ClientNotFoundError():
            text = "Die Anwendung wurde nicht gefunden."
        case UnknownPermissionError(permissions=permissions):
            text = f"Unbekannte Berechtigung: {', '.join(permissions)}"
        case ValueError():
            text = "Bitte geben Sie einen Namen mit höchstens 100 Zeichen an."
        case _:
            # Other errors may hold SQL and its values, so only the log has them.
            logger.error("Client administration failed", exc_info=error)
            text = "Die Aktion ist fehlgeschlagen. Bitte versuchen Sie es erneut."
    return rx.toast.error(text, position="top-right")


def _selected_permissions(form_data: dict) -> list[str]:
    return [
        key.removeprefix(_PERMISSION_FIELD)
        for key, value in form_data.items()
        if key.startswith(_PERMISSION_FIELD) and value == "on"
    ]


@admin_state
class ClientState(rx.State):
    clients: list[Client] = []
    # The permissions by their resource, e.g. "note" for "note:read".
    grouped_permissions: dict[str, list[str]] = {}
    permission_groups: list[str] = []
    is_loading: bool = False
    selected: Client | None = None
    add_modal_open: bool = False
    edit_modal_open: bool = False
    # A new secret, until the dialog that shows it is closed.
    shown_client_id: str = ""
    shown_secret: str = ""

    @rx.event
    def open_add_modal(self) -> None:
        self.add_modal_open = True

    @rx.event
    def close_add_modal(self) -> None:
        self.add_modal_open = False

    @rx.event
    def close_edit_modal(self) -> None:
        self.edit_modal_open = False
        self.selected = None

    @rx.event
    def close_secret_modal(self) -> None:
        self.shown_client_id = ""
        self.shown_secret = ""

    @rx.event
    @requires_admin
    async def load_clients(self) -> None:
        grouped: dict[str, list[str]] = {}
        for permission in sorted(get_access_policy().permissions):
            resource = permission.partition(":")[0]
            grouped.setdefault(resource, []).append(permission)
        self.grouped_permissions = grouped
        self.permission_groups = list(grouped)
        await self._load()

    @rx.event
    @requires_admin
    async def create_client(self, form_data: dict) -> AsyncGenerator[Any]:
        self.is_loading = True
        yield
        try:
            new = await get_client_service().create(
                ClientCreate(
                    name=form_data.get("name", ""),
                    permissions=_selected_permissions(form_data),
                    is_active=bool(form_data.get("is_active")),
                )
            )
            await self._load()
        except Exception as e:
            self.is_loading = False
            yield _error_toast(e)
            return
        self.is_loading = False
        self.add_modal_open = False
        self._show(new)

    @rx.event
    @requires_admin
    async def open_edit_modal(self, client_id: str) -> AsyncGenerator[Any]:
        try:
            self.selected = await get_client_service().get(client_id)
        except Exception as e:
            yield _error_toast(e)
            return
        self.edit_modal_open = True

    @rx.event
    @requires_admin
    async def update_client(self, form_data: dict) -> AsyncGenerator[Any]:
        if self.selected is None:
            return
        self.is_loading = True
        yield
        try:
            changes = ClientUpdate(
                name=form_data.get("name", ""),
                permissions=_selected_permissions(form_data),
                is_active=bool(form_data.get("is_active")),
            )
            await get_client_service().update(self.selected.client_id, changes)
            await self._load()
        except Exception as e:
            self.is_loading = False
            yield _error_toast(e)
            return
        self.is_loading = False
        self.edit_modal_open = False
        self.selected = None
        yield rx.toast.info("Anwendung wurde aktualisiert.", position="top-right")

    @rx.event
    @requires_admin
    async def rotate_secret(self, client_id: str) -> AsyncGenerator[Any]:
        try:
            new = await get_client_service().rotate_secret(client_id)
        except Exception as e:
            yield _error_toast(e)
            return
        self._show(new)

    @rx.event
    @requires_admin
    async def delete_client(self, client_id: str) -> AsyncGenerator[Any]:
        try:
            await get_client_service().delete(client_id)
            await self._load()
        except Exception as e:
            yield _error_toast(e)
            return
        yield rx.toast.info("Anwendung wurde gelöscht.", position="top-right")

    def _show(self, new: NewSecret) -> None:
        self.shown_client_id = new.client.client_id
        self.shown_secret = new.secret

    async def _load(self) -> None:
        self.clients = await get_client_service().list_clients()
