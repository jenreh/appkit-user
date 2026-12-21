import logging
from collections.abc import AsyncGenerator
from typing import Any

import reflex as rx

from appkit_auth.users import (
    EmailAlreadyUsedError,
    UnknownRoleError,
    User,
    UserCreate,
    UserNotFoundError,
    UserUpdate,
    WeakPasswordError,
)
from appkit_auth.users.password_policy import MIN_PASSWORD_LENGTH
from appkit_auth.wiring import get_user_service
from appkit_commons.roles import Role
from appkit_user.authentication.access import admin_state
from appkit_user.authentication.decorators import requires_admin

logger = logging.getLogger(__name__)


def _error_text(error: Exception) -> str:
    """The message for the admin."""
    match error:
        case EmailAlreadyUsedError():
            return "Diese E-Mail-Adresse wird bereits verwendet."
        case UnknownRoleError(roles=roles):
            return f"Unbekannte Rolle: {', '.join(roles)}"
        case WeakPasswordError():
            return (
                "Das Passwort erfüllt die Anforderungen nicht: mindestens "
                f"{MIN_PASSWORD_LENGTH} Zeichen, Groß- und Kleinbuchstaben, "
                "eine Ziffer und ein Sonderzeichen."
            )
    # The text of other errors may hold SQL and its values, so only the log has it.
    logger.error("User administration failed", exc_info=error)
    return "Die Aktion ist fehlgeschlagen. Bitte versuchen Sie es erneut."


@admin_state
class UserState(rx.State):
    users: list[User] = []
    selected_user: User | None = None
    is_loading: bool = False
    available_roles: list[dict[str, str]] = []
    grouped_roles: dict[str, list[dict[str, str]]] = {}
    sorted_group_names: list[str] = []

    add_modal_open: bool = False
    edit_modal_open: bool = False
    search_filter: str = ""
    show_pending_only: bool = False

    @rx.event
    def set_search_filter(self, value: str) -> None:
        """Update the search filter."""
        self.search_filter = value

    @rx.event
    def set_show_pending_only(self, value: bool) -> None:
        """Show only users awaiting admin approval."""
        self.show_pending_only = value

    @rx.var
    def pending_count(self) -> int:
        """Number of users awaiting admin approval."""
        return sum(1 for u in self.users if not u.is_verified)

    @rx.var
    def filtered_users(self) -> list[User]:
        """Return users filtered by search text and the pending toggle."""
        users = (
            [u for u in self.users if not u.is_verified]
            if self.show_pending_only
            else self.users
        )
        if not self.search_filter:
            return users
        search = self.search_filter.lower()
        return [
            u for u in users if search in u.name.lower() or search in u.email.lower()
        ]

    def open_add_modal(self) -> None:
        """Open the add user modal."""
        self.add_modal_open = True

    def close_add_modal(self) -> None:
        """Close the add user modal."""
        self.add_modal_open = False

    def open_edit_modal(self) -> None:
        """Open the edit user modal."""
        self.edit_modal_open = True

    def close_edit_modal(self) -> None:
        """Close the edit user modal."""
        self.edit_modal_open = False
        self.selected_user = None

    @requires_admin
    async def select_user_and_open_edit(self, user_id: int) -> None:
        """Select a user and open the edit modal."""
        await self.select_user(user_id)
        self.open_edit_modal()

    @rx.event
    def set_available_roles(self, roles_list: list[Role]) -> None:
        """Set roles grouped by group in original order."""
        # Normalize roles to dict structure
        roles_dicts = [
            role
            if isinstance(role, dict)
            else {
                "name": role.name,
                "label": role.label,
                "description": role.description or "",
                "group": role.group or "default",
            }
            for role in roles_list
        ]

        # Group roles by group (preserving order)
        grouped: dict[str, list[dict[str, str]]] = {}
        group_order: list[str] = []
        for role in roles_dicts:
            group_name = role.get("group", "default")
            if group_name not in grouped:
                grouped[group_name] = []
                group_order.append(group_name)
            grouped[group_name].append(role)

        self.available_roles = roles_dicts
        self.grouped_roles = grouped
        self.sorted_group_names = group_order

    def _get_selected_roles(self, form_data: dict) -> list[str]:
        """Extract selected roles from form data."""
        return [
            key.split("role_")[1]
            for key, value in form_data.items()
            if key.startswith("role_") and value == "on"
        ]

    async def _load_users(self, limit: int = 200, offset: int = 0) -> None:
        """Internal load logic."""
        self.users = await get_user_service().list_users(limit, offset)

    @requires_admin
    async def load_users(
        self, limit: int = 200, offset: int = 0
    ) -> AsyncGenerator[Any]:
        self.is_loading = True
        yield
        try:
            await self._load_users(limit, offset)
        finally:
            self.is_loading = False

    @requires_admin
    async def create_user(self, form_data: dict) -> AsyncGenerator[Any]:
        self.is_loading = True
        yield
        try:
            roles = self._get_selected_roles(form_data)
            # The add dialog renders the same is_active/is_verified/is_admin
            # switches as the edit dialog, so honour them here too instead of
            # silently falling back to the model defaults.
            new_user = UserCreate(
                name=form_data["name"],
                email=form_data["email"],
                password=form_data["password"],
                is_active=bool(form_data.get("is_active")),
                is_verified=bool(form_data.get("is_verified")),
                is_admin=bool(form_data.get("is_admin")),
                needs_password_reset=True,
                roles=roles,
            )

            await get_user_service().create(new_user)
            await self._load_users()
            self.close_add_modal()
            self.is_loading = False
            yield rx.toast.info(
                f"Benutzer {form_data['email']} angelegt.",
                position="top-right",
            )
        except Exception as e:
            self.is_loading = False
            yield rx.toast.error(_error_text(e), position="top-right")

    @requires_admin
    async def update_user(self, form_data: dict) -> AsyncGenerator[Any]:
        self.is_loading = True
        yield
        try:
            if not self.selected_user:
                self.is_loading = False
                yield rx.toast.error("Kein Benutzer ausgewählt.", position="top-right")
                return

            changes = UserUpdate(
                name=form_data.get("name", ""),
                email=form_data.get("email", ""),
                password=form_data.get("password", ""),
                is_active=bool(form_data.get("is_active")),
                is_verified=bool(form_data.get("is_verified")),
                is_admin=bool(form_data.get("is_admin")),
                roles=self._get_selected_roles(form_data),
            )
            await get_user_service().update(self.selected_user.user_id, changes)

            await self._load_users()
            self.close_edit_modal()
            self.is_loading = False
            yield rx.toast.info(
                f"Benutzer {form_data['email']} wurde aktualisiert.",
                position="top-right",
            )
        except Exception as e:
            self.is_loading = False
            yield rx.toast.error(_error_text(e), position="top-right")

    @requires_admin
    async def delete_user(self, user_id: int) -> AsyncGenerator[Any]:
        self.is_loading = True
        yield
        try:
            await get_user_service().delete(user_id)
            await self._load_users()
            self.is_loading = False
            yield rx.toast.info("Benutzer wurde gelöscht.", position="top-right")
        except UserNotFoundError:
            self.is_loading = False
            yield rx.toast.error(
                "Benutzer kann nicht gelöscht werden, er wurde nicht gefunden.",
                position="top-right",
            )
        except Exception as e:
            self.is_loading = False
            yield rx.toast.error(_error_text(e), position="top-right")

    @requires_admin
    async def approve_user(self, user_id: int) -> AsyncGenerator[Any]:
        """Grant a pending user access to the app."""
        self.is_loading = True
        yield
        try:
            approved = await get_user_service().approve(user_id)
            await self._load_users()
            self.is_loading = False
            yield rx.toast.info(
                f"Benutzer {approved.email} wurde freigegeben.",
                position="top-right",
            )
        except UserNotFoundError:
            self.is_loading = False
            yield rx.toast.error("Benutzer wurde nicht gefunden.", position="top-right")
        except Exception as e:
            self.is_loading = False
            yield rx.toast.error(_error_text(e), position="top-right")

    @requires_admin
    async def select_user(self, user_id: int) -> None:
        try:
            self.selected_user = await get_user_service().get(user_id)
        except UserNotFoundError:
            self.selected_user = None

    @requires_admin
    async def user_has_role(self, role_name: str) -> bool:
        """Check if the selected user has a specific role."""
        if not self.selected_user:
            return False
        return role_name in self.selected_user.roles
