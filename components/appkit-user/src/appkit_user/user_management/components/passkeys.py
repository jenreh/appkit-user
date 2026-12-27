"""Passkey management for the user's existing profile page."""

import reflex as rx

import appkit_mantine as mn
from appkit_auth.passkeys import PasskeyInfo
from appkit_user.user_management.components.password_section import password_section
from appkit_user.user_management.states.passkey_states import PasskeyProfileState


def _date(value: rx.Var) -> rx.Var[str]:
    """The day of a timestamp, as ``YYYY-MM-DD``."""
    return value.to(str)[:10]


def _passkey_row(key: rx.Var[PasskeyInfo]) -> rx.Component:
    return mn.paper(
        mn.stack(
            rx.cond(
                PasskeyProfileState.editing_id == key.id,
                mn.group(
                    mn.text_input(
                        label="Name des Passkeys",
                        value=PasskeyProfileState.edit_name,
                        on_change=PasskeyProfileState.set_edit_name,
                        custom_attrs={"maxLength": 100},
                    ),
                    mn.button(
                        "Speichern",
                        on_click=PasskeyProfileState.rename_passkey,
                        loading=PasskeyProfileState.is_loading,
                    ),
                    mn.button(
                        "Abbrechen",
                        variant="subtle",
                        on_click=PasskeyProfileState.edit_passkey(0, ""),
                    ),
                    align="flex-end",
                ),
                mn.group(
                    mn.text(key.name, fw=500),
                    mn.group(
                        mn.button(
                            "Umbenennen",
                            variant="subtle",
                            on_click=PasskeyProfileState.edit_passkey(key.id, key.name),
                            disabled=PasskeyProfileState.is_loading,
                        ),
                        mn.delete_dialog(
                            title="Passkey löschen",
                            content=key.name,
                            on_click=PasskeyProfileState.delete_passkey(key.id),
                            action_loading=PasskeyProfileState.is_loading,
                            variant="subtle",
                            color="red",
                        ),
                    ),
                    justify="space-between",
                ),
            ),
            mn.text("Hinzugefügt: ", _date(key.created), size="xs", c="dimmed"),
            rx.cond(
                key.last_used_at,
                mn.text(
                    "Zuletzt verwendet: ",
                    _date(key.last_used_at),
                    size="xs",
                    c="dimmed",
                ),
            ),
            gap="xs",
        ),
        p="sm",
        with_border=True,
    )


def _password_off() -> rx.Component:
    return mn.stack(
        mn.divider(my="sm"),
        mn.text("Anmeldung nur mit Passkey", fw=500),
        mn.text(
            "Ohne Passwort kann niemand dein Passwort erraten oder abgreifen. "
            "Verlierst du alle Passkeys, hilft nur ein Administrator.",
            size="sm",
            c="dimmed",
        ),
        rx.cond(
            PasskeyProfileState.password_blocker != "",
            mn.text(PasskeyProfileState.password_blocker, size="sm", c="dimmed"),
        ),
        mn.button(
            "Passwort deaktivieren",
            variant="default",
            on_click=PasskeyProfileState.disable_password,
            disabled=PasskeyProfileState.password_blocker != "",
            loading=PasskeyProfileState.is_loading,
            full_width=True,
        ),
        gap="xs",
    )


def password_enable_section() -> rx.Component:
    """Shown instead of the password change while the password is off."""
    return password_section(
        title="Passwort aktivieren",
        description=(
            "Du meldest dich nur mit Passkey an. Ein neues Passwort aktiviert die "
            "Anmeldung mit Passwort wieder. Es muss der Passwort-Richtlinie "
            "entsprechen:"
        ),
        submit_label="Passwort aktivieren",
        on_submit=PasskeyProfileState.enable_password,
    )


def _help() -> rx.Component:
    return mn.stack(
        mn.group(
            rx.icon("fingerprint", size=20),
            mn.title("Passkeys", size="h4"),
            align="center",
            gap="sm",
        ),
        mn.text(
            "Melde dich mit einem Passkey an. Du kannst mehrere Passkeys "
            "hinzufügen und verwalten.",
            size="sm",
            c="dimmed",
        ),
    )


def _review_alert() -> rx.Component:
    return mn.alert(
        mn.stack(
            mn.text(
                "Dein Passwort wurde zurückgesetzt. Prüfe, ob alle Passkeys von "
                "dir sind.",
                size="sm",
            ),
            mn.group(
                mn.button("Behalten", on_click=PasskeyProfileState.keep_passkeys),
                mn.button(
                    "Alle entfernen",
                    color="red",
                    on_click=PasskeyProfileState.delete_all_passkeys,
                ),
            ),
        ),
        color="yellow",
    )


def _add_passkey() -> rx.Component:
    return mn.stack(
        mn.text_input(
            label="Name des neuen Passkeys",
            left_section=rx.icon("fingerprint", size=16),
            placeholder="z. B. Mein Laptop",
            value=PasskeyProfileState.passkey_name,
            on_change=PasskeyProfileState.set_passkey_name,
            custom_attrs={"maxLength": 100},
            disabled=PasskeyProfileState.is_loading,
        ),
        mn.button(
            "Passkey hinzufügen",
            on_click=PasskeyProfileState.add_passkey,
            loading=PasskeyProfileState.is_loading,
            full_width=True,
        ),
        gap="md",
    )


def _controls() -> rx.Component:
    return mn.stack(
        rx.cond(
            PasskeyProfileState.error_message,
            mn.alert(PasskeyProfileState.error_message, color="red"),
        ),
        rx.cond(PasskeyProfileState.needs_review, _review_alert()),
        rx.cond(
            PasskeyProfileState.passkeys,
            mn.stack(rx.foreach(PasskeyProfileState.passkeys, _passkey_row), gap="sm"),
            mn.text("Noch keine Passkeys hinzugefügt.", size="sm", c="dimmed"),
        ),
        _add_passkey(),
        rx.cond(~PasskeyProfileState.passkey_only, _password_off()),
        gap="md",
    )


def passkey_profile_section() -> rx.Component:
    """List, add, rename and delete the current user's passkeys."""
    return rx.cond(
        PasskeyProfileState.enabled,
        mn.stack(
            mn.divider(my="md"),
            mn.grid(
                mn.grid_col(_help(), span={"base": 12, "md": 5}),
                mn.grid_col(_controls(), span={"base": 12, "md": 7}),
                gutter="xl",
                w="100%",
            ),
            on_mount=PasskeyProfileState.load_passkeys,
            w="100%",
            gap="md",
        ),
    )
