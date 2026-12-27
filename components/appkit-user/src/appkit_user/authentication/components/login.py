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
                rx.form(
                    mn.stack(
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
                        mn.text_input(
                            name="username",
                            left_section=rx.icon("user", size=17),
                            placeholder="Deine E-Mail-Adresse",
                            # "webauthn" lets the browser suggest passkeys here.
                            # Given as attributes: the component would turn an
                            # ``auto_complete`` argument into a CSS property.
                            custom_attrs={
                                "autoComplete": "username webauthn",
                                "autoFocus": True,
                            },
                            required=True,
                            size="md",
                        ),
                        mn.password_input(
                            name="password",
                            left_section=rx.icon("lock", size=17),
                            placeholder="Dein Passwort",
                            custom_attrs={"autoComplete": "current-password"},
                            required=True,
                            size="md",
                        ),
                        mn.button(
                            "Anmelden",
                            type="submit",
                            size="md",
                            full_width=True,
                            mt="xs",
                            loading=LoginState.is_loading,
                        ),
                        mn.group(
                            app_link(
                                "Passwort vergessen?", "/password-reset", size="sm"
                            ),
                            justify="flex-end",
                            w="100%",
                        ),
                        gap="xs",
                    ),
                    on_submit=LoginState.login_with_password,
                    on_mount=LoginState.offer_passkey_autofill,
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
