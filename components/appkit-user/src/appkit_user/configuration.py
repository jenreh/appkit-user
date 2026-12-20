"""Settings of appkit-user: those of appkit-auth plus the ones for Reflex."""

from pydantic import Field

from appkit_auth.configuration import AuthConfiguration
from appkit_auth.public_path import app_slug
from appkit_commons.registry import service_registry


class AuthenticationConfiguration(AuthConfiguration):
    """The `authentication` section of a Reflex app."""

    auth_token_refresh_delta: int = 10  # minutes
    session_monitor_interval_seconds: int = 60  # seconds between session checks

    # Prefix of the browser storage keys. Apps on one origin need distinct
    # keys. "" derives it from the app path prefix: "knai_" under /knai.
    storage_key_prefix: str = Field(default="", pattern=r"^[A-Za-z0-9_]*$")

    session_filter_enabled: bool = True  # kill switch for the guard
    # fnmatch glob allowlist; everything not matched here is default-deny.
    public_routes: list[str] = [
        "/login",
        "/password-reset",
        "/password-reset/confirm",
        "/oauth/*/callback",
    ]
    # fnmatch globs that stay guarded even when a public_routes glob matches,
    # e.g. "/examples/copilotkit" under a public "/examples/*".
    protected_routes: list[str] = []
    # Gate WebSocket events by the handler they target instead of the page
    # path the client declares (which a crafted client can fake). Only
    # handlers marked public, and public_states, then run without a session.
    # False restores the route check: every event on a public route passes.
    session_filter_state: bool = True
    # Dotted class paths (fnmatch globs) of states whose handlers may run
    # without a session, e.g. "my_app.pages.landing.*". Only read when
    # session_filter_state is on.
    public_states: list[str] = []

    # Users who await approval are fenced to this route.
    welcome_route: str = "/welcome"

    @property
    def effective_storage_key_prefix(self) -> str:
        """storage_key_prefix, or the one derived from the app path prefix."""
        if self.storage_key_prefix:
            return self.storage_key_prefix
        slug = app_slug()
        return f"{slug}_" if slug else ""


def get_user_config() -> AuthenticationConfiguration:
    """The registered settings of the Reflex app."""
    return service_registry().get(AuthenticationConfiguration)
