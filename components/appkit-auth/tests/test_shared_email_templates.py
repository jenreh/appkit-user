"""Rendering shared email layouts from a configured template directory."""

from pathlib import Path
from unittest.mock import patch

from appkit_auth.configuration import (
    AuthConfiguration,
    MockEmailConfig,
    PasswordResetConfig,
)
from appkit_auth.mail.providers import MockEmailProvider


def test_custom_template_extends_layout_and_escapes_account_data(
    tmp_path: Path,
) -> None:
    (tmp_path / "layout.html").write_text(
        "<h1>{{ brand_name }}</h1>{% block body %}{% endblock %}"
    )
    (tmp_path / "security_notice.html").write_text(
        '{% extends "layout.html" %}{% block body %}<p>{{ notice }}</p>{% endblock %}'
    )
    config = AuthConfiguration(
        server_url="https://example.com",
        server_port=443,
        password_reset=PasswordResetConfig(templates_dir=tmp_path),
    )
    provider = MockEmailProvider(MockEmailConfig(from_name="Host & Co."))

    with patch("appkit_auth.mail.providers.get_auth_config", return_value=config):
        html = provider._render_template("security_notice.html", notice="<test>")  # noqa: SLF001

    assert html == "<h1>Host &amp; Co.</h1><p>&lt;test&gt;</p>"
