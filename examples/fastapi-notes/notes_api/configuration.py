"""Loads `configuration/config.yaml`. Import this module before you use a service."""

import secrets

from appkit_auth.configuration import AuthConfiguration, JwtConfig
from appkit_commons.configuration.configuration import ApplicationConfig
from appkit_commons.registry import service_registry


class AppConfig(ApplicationConfig):
    authentication: AuthConfiguration


service_registry().configure(AppConfig)

# Signs the tokens of client apps. This example makes a new key at each start, so
# that it needs no setup. Your app sets `authentication.jwt` in config.yaml with a
# `secret:` value, or old tokens and other processes can't check them.
service_registry().get(AuthConfiguration).jwt = JwtConfig(
    signing_key=secrets.token_urlsafe(48), audience="team-notes"
)
