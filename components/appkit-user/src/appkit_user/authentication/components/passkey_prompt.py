"""The dialog of ``PasskeyPromptState``."""

import reflex as rx

import appkit_mantine as mn
from appkit_user.authentication.passkey_prompt import PasskeyPromptState
from appkit_user.user_management.states.passkey_states import PasskeyProfileState

_DEFAULT_NAME = "Mein Passkey"


def _enroll() -> rx.Component:
    return mn.stack(
        mn.text(
            "Melde dich künftig mit Fingerabdruck, Gesicht oder Geräte-PIN an. "
            "Passkeys können nicht durch gefälschte Seiten abgegriffen werden.",
            size="sm",
        ),
        mn.group(
            mn.button(
                "Nicht jetzt", variant="subtle", on_click=PasskeyPromptState.dismiss
            ),
            mn.button(
                "Passkey einrichten",
                on_click=[
                    PasskeyProfileState.set_passkey_name(_DEFAULT_NAME),
                    PasskeyProfileState.add_passkey,
                    PasskeyPromptState.close,
                ],
            ),
            justify="flex-end",
        ),
    )


def _review() -> rx.Component:
    return mn.stack(
        mn.text(
            "Dein Passwort wurde zurückgesetzt. Falls jemand Zugriff auf dein Konto "
            "hatte, kann er einen eigenen Passkey hinzugefügt haben. Bist du "
            "unsicher, entferne alle und richte deine Passkeys neu ein.",
            size="sm",
        ),
        mn.group(
            mn.button(
                "Alle Passkeys entfernen",
                color="red",
                variant="subtle",
                on_click=[
                    PasskeyProfileState.delete_all_passkeys,
                    PasskeyPromptState.close,
                ],
            ),
            mn.button(
                "Behalten",
                on_click=[
                    PasskeyProfileState.keep_passkeys,
                    PasskeyPromptState.close,
                ],
            ),
            justify="flex-end",
        ),
    )


def passkey_prompt() -> rx.Component:
    """Include it on pages for signed-in users. ``authenticated_page`` does."""
    return mn.box(
        mn.modal(
            rx.cond(PasskeyPromptState.kind == "review", _review(), _enroll()),
            title=rx.cond(
                PasskeyPromptState.kind == "review",
                "Prüfe deine Passkeys",
                "Passkey einrichten?",
            ),
            opened=PasskeyPromptState.kind != "",
            on_close=PasskeyPromptState.close,
            centered=True,
        ),
        on_mount=PasskeyPromptState.check,
    )
