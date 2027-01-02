import logging
from typing import Any

import reflex as rx

import appkit_mantine as mn
from appkit_auth.configuration import OAuthProvider
from appkit_auth.public_path import public_path
from appkit_user.authentication.components.components import (
    app_link,
    themed_logo,
)
from appkit_user.authentication.states import LoginState

logger = logging.getLogger(__name__)


def _icon_src(name: str) -> str:
    """Icon URL with the app path prefix, so it resolves below the site root."""
    return public_path(f"/icons/{name}")


def _color_mode_button() -> rx.Component:
    """Switch between light and dark mode."""
    return mn.action_icon(
        rx.color_mode_cond(rx.icon("sun", size=18), rx.icon("moon", size=18)),
        on_click=rx.toggle_color_mode,
        variant="subtle",
        color="gray",
        opacity="0.8",
        aria_label="Farbschema wechseln",
    )


def oauth_button(
    provider: OAuthProvider,
    text: str,
    icon_light: str,
    enabled_var: rx.Var[bool],
    icon_dark: str | None = None,
    **kwargs: Any,
) -> rx.Component:
    """Helper to render an OAuth login button."""
    if icon_dark:
        icon = themed_logo(icon_light, icon_dark, w=20, h=20)
    else:
        icon = mn.image(src=icon_light, w=20, h=20)

    return rx.cond(
        enabled_var,
        mn.button(
            text,
            left_section=icon,
            right_section=mn.box(),
            loading=LoginState.is_loading,
            on_click=LoginState.login_with_provider(provider),
            **kwargs,
        ),
    )


def oauth_login_splash(
    provider: OAuthProvider,
    message: str = "Anmeldung mit {provider}...",
    logo: str = "/img/appkit_logo.svg",
    logo_dark: str = "/img/appkit_logo_dark.svg",
) -> rx.Component:
    """Render a splash screen while handling OAuth callback."""
    return mn.center(
        mn.card(
            mn.stack(
                themed_logo(
                    light=public_path(logo),
                    dark=public_path(logo_dark),
                    w="180px",
                    style={"margin_left": "0px", "object_fit": "contain"},
                ),
                mn.group(
                    mn.text(message.format(provider=provider)),
                    mn.loader(size="sm"),
                    gap="lg",
                ),
            ),
            padding="lg",
            radius="md",
            with_border=True,
            w=400,
        ),
        h="100vh",
    )


def _email_input() -> rx.Component:
    return mn.text_input(
        name="username",
        left_section=rx.icon("user", size=17),
        placeholder="Deine E-Mail-Adresse",
        # The autocomplete attribute also allows saved passkey suggestions.
        custom_attrs={"autoComplete": "username webauthn", "autoFocus": True},
        required=True,
        size="md",
    )


def _password_input() -> rx.Component:
    return mn.password_input(
        name="password",
        left_section=rx.icon("lock", size=17),
        placeholder="Dein Passwort",
        custom_attrs={"autoComplete": "current-password"},
        required=True,
        size="md",
    )


def _submit_login() -> rx.Component:
    return mn.button(
        "Anmelden",
        type="submit",
        size="md",
        full_width=True,
        mt="xs",
        loading=LoginState.is_loading,
    )


def _password_reset_link() -> rx.Component:
    return mn.group(
        app_link("Passwort vergessen?", "/password-reset", size="sm"),
        justify="flex-end",
        w="100%",
    )


def _legacy_login_form() -> rx.Component:
    return rx.form(
        mn.stack(
            _email_input(),
            _password_input(),
            _submit_login(),
            _password_reset_link(),
            gap="xs",
        ),
        on_submit=LoginState.login_with_password,
        on_mount=LoginState.offer_passkey_autofill,
    )


def _new_approval() -> rx.Component:
    return rx.form(
        mn.stack(_email_input(), _submit_login(), gap="xs"),
        on_submit=LoginState.begin_email_approval,
        on_mount=LoginState.offer_passkey_autofill,
    )


def _approved_password_form() -> rx.Component:
    return rx.form(
        mn.stack(_password_input(), _submit_login(), _password_reset_link(), gap="xs"),
        on_submit=LoginState.login_with_password,
    )


def _pending_approval() -> rx.Component:
    seconds = LoginState.approval_resend_seconds
    cooling_down = seconds > 0
    return mn.stack(
        mn.text(
            "Falls die Adresse für die Anmeldung verfügbar ist, erhalten Sie eine E-Mail."
        ),
        mn.text("Öffnen Sie den Link und geben Sie diesen Code ein:"),
        mn.group(
            mn.text(
                LoginState.approval_code,
                fw="700",
                size="xl",
                text_align="center",
                letter_spacing="0.4em",
            ),
            mn.action_icon(
                rx.icon("copy", size=18),
                variant="subtle",
                aria_label="Code kopieren",
                on_click=rx.set_clipboard(LoginState.approval_code),
            ),
            justify="center",
            gap="sm",
        ),
        mn.button(
            rx.cond(
                cooling_down,
                f"E-Mail erneut senden ({seconds.to_string()} s)",
                "E-Mail erneut senden",
            ),
            variant="outline",
            disabled=cooling_down,
            style={
                "border_color": rx.cond(
                    cooling_down, "var(--mantine-color-dimmed)", ""
                ),
                "background_color": rx.cond(cooling_down, "transparent", ""),
            },
            on_click=LoginState.begin_email_approval({}, True),
        ),
        gap="xs",
    )


def _approval_form() -> rx.Component:
    step = LoginState.approval_step
    remembered = LoginState.enable_passkeys & (
        LoginState.passkey_preference == "passkey"
    )
    return mn.stack(
        rx.match(
            step,
            ("pending", _pending_approval()),
            ("password", _approved_password_form()),
            ("passkey", mn.text("Bestätigt. Melden Sie sich mit Ihrem Passkey an.")),
            (
                "expired",
                mn.text(
                    "Die Bestätigung ist abgelaufen. Fordern Sie eine neue E-Mail an."
                ),
            ),
            rx.cond(
                remembered,
                rx.fragment(),
                _new_approval(),
            ),
        ),
        rx.cond(
            (step != "") | remembered,
            mn.button(
                "Andere Anmeldeoptionen",
                variant="outline",
                on_click=LoginState.reset_email_approval,
            ),
        ),
        gap="xs",
    )


def login_form(logo: str, logo_dark: str, margin_left: str = "0px") -> rx.Component:
    return mn.center(
        mn.card(
            mn.stack(
                mn.group(
                    themed_logo(
                        light=logo,
                        dark=logo_dark,
                        h=60,
                        w="auto",
                        style={"marginLeft": margin_left, "objectFit": "contain"},
                    ),
                    align="center",
                    justify="flex-start",
                    mb="xs",
                ),
                rx.cond(
                    LoginState.error_message,
                    mn.alert(
                        LoginState.error_message,
                        color="pink",
                        variant="light",
                        radius="sm",
                        p="6px",
                    ),
                ),
                rx.cond(
                    rx.State.is_hydrated,
                    rx.cond(
                        LoginState.email_approval_enabled,
                        _approval_form(),
                        _legacy_login_form(),
                    ),
                ),
                rx.cond(
                    LoginState.enable_github_oauth
                    | LoginState.enable_azure_oauth
                    | LoginState.enable_google_oauth
                    | LoginState.enable_apple_oauth
                    | LoginState.enable_passkeys,
                    mn.stack(
                        mn.divider(label="oder", label_position="center"),
                        rx.cond(
                            LoginState.enable_passkeys,
                            mn.button(
                                "Mit Passkey anmelden",
                                left_section=rx.icon("fingerprint", size=20),
                                right_section=mn.box(),
                                on_click=LoginState.login_with_passkey,
                                loading=LoginState.is_loading,
                                variant="default",
                                size="md",
                                fw="300",
                                justify="space-between",
                                full_width=True,
                            ),
                        ),
                        oauth_button(
                            provider=OAuthProvider.GOOGLE,
                            text="Mit Google anmelden",
                            icon_light=_icon_src("google.svg"),
                            icon_dark=_icon_src("google_dark.svg"),
                            enabled_var=LoginState.enable_google_oauth,
                            variant="default",
                            size="md",
                            fw="300",
                            justify="space-between",
                            full_width=True,
                        ),
                        oauth_button(
                            provider=OAuthProvider.APPLE,
                            text="Mit Apple anmelden",
                            icon_light=_icon_src("apple.svg"),
                            icon_dark=_icon_src("apple_dark.svg"),
                            enabled_var=LoginState.enable_apple_oauth,
                            variant="default",
                            size="md",
                            fw="300",
                            justify="space-between",
                            full_width=True,
                        ),
                        oauth_button(
                            provider=OAuthProvider.AZURE,
                            text="Mit Microsoft anmelden",
                            icon_light=_icon_src("microsoft.svg"),
                            icon_dark=_icon_src("microsoft_dark.svg"),
                            enabled_var=LoginState.enable_azure_oauth,
                            variant="default",
                            size="md",
                            fw="300",
                            justify="space-between",
                            full_width=True,
                        ),
                        oauth_button(
                            provider=OAuthProvider.GITHUB,
                            text="Mit Github anmelden",
                            icon_light=_icon_src("GitHub_light.svg"),
                            icon_dark=_icon_src("GitHub_dark.svg"),
                            enabled_var=LoginState.enable_github_oauth,
                            variant="default",
                            size="md",
                            fw="300",
                            justify="space-between",
                            full_width=True,
                        ),
                        gap="xs",
                    ),
                ),
                mn.group(
                    _color_mode_button(),
                    justify="flex-end",
                ),
                gap="lg",
            ),
            padding="lg",
            radius="md",
            with_border=True,
            w=400,  # min-w-[26em] approx 400px
        ),
    )
