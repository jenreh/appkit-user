"""The layouts of the pages. appkit-user leaves them to the app."""

from collections.abc import Callable
from typing import Any

import reflex as rx

import appkit_mantine as mn
from appkit_user.authentication.components import logout_button, requires_admin
from appkit_user.authentication.states import UserSession


def app_layout(content: rx.Component) -> rx.Component:
    """For pages that need a login."""
    return mn.app_shell(
        mn.app_shell.header(
            mn.group(
                mn.title("Team notes", order=3, visible_from="sm"),
                _link("Notes", "/"),
                _link("Profile", "/profile"),
                # Only hides the link. The page and its events have their own check.
                requires_admin(_link("Users", "/admin/users")),
                requires_admin(_link("Apps", "/admin/clients")),
                mn.text(
                    UserSession.user.name,
                    c="dimmed",
                    size="sm",
                    ml="auto",
                    visible_from="sm",
                ),
                logout_button("Sign out", variant="default"),
                h="100%",
                px="md",
                wrap="nowrap",
            ),
        ),
        mn.app_shell.main(mn.container(content, size="md")),
        header={"height": 60},
        padding="md",
    )


def _link(label: str, href: str) -> rx.Component:
    anchor = mn.anchor(label, size="sm", custom_attrs={"component": "span"})
    return rx.link(anchor, href=href, underline="none")


def public_layout(
    route: str | None = None, title: str | None = None, on_load: Any = None
) -> Callable[[Callable[[], rx.Component]], rx.Component]:
    """For the pages of appkit-user that are open to everyone, e.g. the login."""

    def decorator(content: Callable[[], rx.Component]) -> rx.Component:
        @rx.page(route=route, title=title, on_load=on_load)
        def page() -> rx.Component:
            return mn.box(content(), pt="12vh")

        return page

    return decorator
