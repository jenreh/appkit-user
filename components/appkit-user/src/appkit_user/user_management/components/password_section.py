"""The layout that both ways of setting a password on the profile page share."""

import reflex as rx
from reflex.event import EventType

import appkit_mantine as mn
from appkit_user.authentication.components.components import password_rules_checklist
from appkit_user.user_management.states.profile_states import (
    MIN_PASSWORD_LENGTH,
    ProfileState,
)


def _help(title: str, description: str) -> rx.Component:
    """Title, explanation and the rules that the new password meets."""
    return mn.stack(
        mn.group(
            rx.icon("key-round", size=20),
            mn.title(title, size="h4"),
            align="center",
            gap="sm",
        ),
        mn.text(description, size="sm", c="dimmed"),
        mn.stack(
            password_rules_checklist(
                has_length=ProfileState.has_length,
                has_upper=ProfileState.has_upper,
                has_lower=ProfileState.has_lower,
                has_digit=ProfileState.has_digit,
                has_special=ProfileState.has_special,
                length_label=f"Mindestens {MIN_PASSWORD_LENGTH} Zeichen",
                upper_label="Mindestens ein Großbuchstabe",
                lower_label="Mindestens ein Kleinbuchstabe",
                digit_label="Mindestens eine Zahl",
                special_label="Mindestens ein Sonderzeichen",
            ),
            gap="xs",
            mt="md",
        ),
    )


def _new_password_fields() -> rx.Component:
    """New password with strength meter, and its confirmation."""
    return rx.fragment(
        mn.password_input(
            label="Neues Passwort",
            left_section=rx.icon("lock-keyhole-open", size=16),
            placeholder="Dein neues Passwort...",
            name="new_password",
            value=ProfileState.new_password,
            on_change=ProfileState.set_new_password,
            custom_attrs={"autoComplete": "new-password"},
            required=True,
        ),
        rx.cond(
            ProfileState.strength_value > 0,
            mn.progress(value=ProfileState.strength_value, size="sm", radius="xl"),
        ),
        mn.password_input(
            label="Passwort bestätigen",
            left_section=rx.icon("lock-keyhole", size=16),
            placeholder="bestätige dein neues Passwort",
            error=ProfileState.password_error,
            name="confirm_password",
            value=ProfileState.confirm_password,
            on_change=ProfileState.set_confirm_password,
            custom_attrs={"autoComplete": "new-password"},
            required=True,
        ),
    )


def password_section(
    *,
    title: str,
    description: str,
    submit_label: str,
    on_submit: EventType,
    current_password: rx.Component | None = None,
) -> rx.Component:
    """Help on the left, the form on the right."""
    fields = [] if current_password is None else [current_password]
    return mn.grid(
        mn.grid_col(_help(title, description), span={"base": 12, "md": 5}),
        mn.grid_col(
            rx.form(
                mn.stack(
                    *fields,
                    _new_password_fields(),
                    mn.button(submit_label, type="submit", full_width=True),
                    gap="md",
                ),
                on_submit=on_submit,
                class_name="w-full",
            ),
            span={"base": 12, "md": 7},
        ),
        gutter="xl",
        w="100%",
    )
