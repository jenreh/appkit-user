"""The settings that the administration commands read from the project."""

from typing import Any, Final

from pydantic import model_validator
from pydantic_settings import SettingsConfigDict

from appkit_auth.configuration import AuthConfiguration
from appkit_commons.configuration.configuration import ApplicationConfig

__all__ = ["CliApplicationConfig", "CliAuthConfiguration"]

# Their secrets may be missing on the computer of an administrator.
_NOT_NEEDED: Final = frozenset({"email_provider", "jwt", "oauth_providers"})


class CliAuthConfiguration(AuthConfiguration):
    """The `authentication` section, without what only the running app needs.

    Settings that appkit-auth does not know are ignored, because a Reflex app
    has more of them.
    """

    model_config = SettingsConfigDict(extra="ignore")

    @model_validator(mode="before")
    @classmethod
    def _leave_out(cls, values: dict[str, Any]) -> dict[str, Any]:
        return {name: v for name, v in values.items() if name not in _NOT_NEEDED}


class CliApplicationConfig(ApplicationConfig):
    """The `app` section."""

    authentication: CliAuthConfiguration
