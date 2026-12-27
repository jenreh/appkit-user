"""The pages are built from appkit-mantine, not from Radix Themes."""

import re
from collections.abc import Callable
from functools import partial

import pytest
import reflex as rx

from appkit_auth.configuration import OAuthProvider
from appkit_user.authentication.components import (
    default_fallback,
    login_form,
    password_reset_confirm_form,
    password_reset_request_form,
    welcome_pending,
)
from appkit_user.authentication.components.passkey_prompt import passkey_prompt
from appkit_user.authentication.pages import page as oauth_callback_page
from appkit_user.user_management.components import (
    clients_table,
    user_profile_view,
    users_table,
)

_LOGOS = {"logo": "/logo.svg", "logo_dark": "/logo_dark.svg"}

# The link stays, as only it navigates without loading the page again.
_ALLOWED = {"Link"}


@pytest.mark.parametrize(
    "build",
    [
        pytest.param(partial(login_form, **_LOGOS), id="login"),
        pytest.param(partial(password_reset_request_form, **_LOGOS), id="request"),
        pytest.param(partial(password_reset_confirm_form, **_LOGOS), id="confirm"),
        pytest.param(partial(oauth_callback_page, OAuthProvider.GITHUB), id="oauth"),
        pytest.param(welcome_pending, id="welcome"),
        pytest.param(default_fallback, id="fallback"),
        pytest.param(passkey_prompt, id="passkey-prompt"),
        pytest.param(user_profile_view, id="profile"),
        pytest.param(users_table, id="users"),
        pytest.param(clients_table, id="clients"),
    ],
)
def test_uses_no_radix_themes_component(build: Callable[[], rx.Component]) -> None:
    radix = set(re.findall(r"RadixThemes(\w+)", str(build())))

    assert radix <= _ALLOWED
