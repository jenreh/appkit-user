from typing import Any

import reflex as rx

import appkit_mantine as mn
from appkit_user.authentication.states import UserSession
from appkit_user.user_management.components.passkeys import (
    passkey_profile_section,
    password_enable_section,
)
from appkit_user.user_management.components.password_section import password_section
from appkit_user.user_management.states.passkey_states import PasskeyProfileState
from appkit_user.user_management.states.profile_states import ProfileState


def _status_row(label: str, active: bool = False) -> rx.Component:
    """Render a single status row with icon."""
    return mn.group(
        mn.text(label, w=120, size="sm", style={"whiteSpace": "nowrap"}),
        rx.cond(
            active,
            rx.icon(
                "circle-check",
                size=20,
                color="var(--mantine-color-teal-6)",
                stroke_width=2,
            ),
            rx.icon(
                "circle-x",
                size=20,
                color="var(--mantine-color-red-5)",
                stroke_width=2,
            ),
        ),
        w="100%",
        align="center",
        gap="xs",
    )


def _status_section() -> rx.Component:
    """Render the user status section."""
    return mn.stack(
        mn.group(
            rx.icon("shield", size=16, stroke_width=1.5),
            mn.text("Status", size="sm", fw=500),
            w="100%",
            align="center",
            gap="xs",
        ),
        rx.cond(
            UserSession.user,
            mn.stack(
                _status_row("Administrator", UserSession.user.is_admin),
                _status_row("Aktiv", UserSession.user.is_active),
                _status_row("Verifiziert", UserSession.user.is_verified),
                gap="xs",
            ),
            mn.stack(
                _status_row("Administrator", False),
                _status_row("Aktiv", False),
                _status_row("Verifiziert", False),
                gap="xs",
            ),
        ),
        w="100%",
        gap="xs",
    )


def _personal_info_section() -> rx.Component:
    """Render the personal information form section."""
    return mn.grid(
        mn.grid_col(
            mn.stack(
                mn.group(
                    rx.icon("square-user-round", size=20),
                    mn.title("Persönliche Informationen", size="h4"),
                    align="center",
                    gap="sm",
                ),
                mn.text(
                    "Aktualisiere deine persönlichen Informationen.",
                    size="sm",
                    c="dimmed",
                ),
            ),
            span={"base": 12, "md": 5},
        ),
        mn.grid_col(
            rx.form(
                mn.stack(
                    mn.text_input(
                        label="Name",
                        left_section=rx.icon("user", size=16),
                        placeholder="Dein Name",
                        name="lastname",
                        default_value=UserSession.user.name,
                        read_only=True,
                    ),
                    mn.text_input(
                        label="E-Mail / Benutzername",
                        left_section=rx.icon("at-sign", size=16),
                        placeholder="Deine E-Mail-Adresse",
                        default_value=UserSession.user.email,
                        name="mail",
                        read_only=True,
                    ),
                    _status_section(),
                    gap="md",
                ),
            ),
            span={"base": 12, "md": 7},
        ),
        gutter="xl",
        w="100%",
    )


def _password_change_section() -> rx.Component:
    """Render the password change form section."""
    return password_section(
        title="Passwort ändern",
        description=(
            "Aktualisiere dein Passwort. Ein neues Passwort muss der "
            "Passwort-Richtlinie entsprechen:"
        ),
        submit_label="Passwort aktualisieren",
        on_submit=ProfileState.handle_password_update,
        current_password=mn.password_input(
            label="Aktuelles Passwort",
            left_section=rx.icon("lock", size=16),
            placeholder="dein aktuelles Passwort",
            name="current_password",
            value=ProfileState.current_password,
            on_change=ProfileState.set_current_password,
            custom_attrs={"autoComplete": "current-password"},
            required=True,
        ),
    )


def user_profile_view(**kwargs: Any) -> rx.Component:
    """Render the user profile view content."""
    return mn.stack(
        _personal_info_section(),
        mn.divider(my="md"),
        rx.cond(
            PasskeyProfileState.passkey_only,
            password_enable_section(),
            _password_change_section(),
        ),
        passkey_profile_section(),
        **kwargs,
    )
