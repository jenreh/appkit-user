"""Tests for authenticated SMTP delivery."""

from pathlib import Path
from unittest.mock import patch

import pytest

from appkit_auth.configuration import AuthConfiguration
from appkit_auth.mail.providers import EmailProviderBase, EmailServiceFactory


def _smtp_provider(inline_favicon: Path | None = None) -> EmailProviderBase:
    config = AuthConfiguration.model_validate(
        {
            "server_url": "https://example.com",
            "server_port": 443,
            "email_provider": {
                "provider": "smtp",
                "host": "smtp.example.com",
                "username": "smtp-user",
                "password": "smtp-test-value",
                "from_email": "noreply@example.com",
                "from_name": "AppKit",
                "inline_favicon": inline_favicon,
            },
        }
    )
    provider = EmailServiceFactory.create_provider(config)
    assert provider is not None
    return provider


class TestSmtpEmailProvider:
    @pytest.mark.asyncio
    async def test_authenticates_after_verified_starttls(self) -> None:
        provider = _smtp_provider()

        with patch("smtplib.SMTP") as smtp_factory:
            client = smtp_factory.return_value.__enter__.return_value
            assert await provider.send_email("user@example.com", "Test", "<p>Hello</p>")

        assert smtp_factory.call_args.args == ("smtp.example.com", 587)
        assert [call[0] for call in client.method_calls] == [
            "starttls",
            "login",
            "send_message",
        ]
        tls = client.starttls.call_args.kwargs["context"]
        assert tls.check_hostname
        client.login.assert_called_once_with("smtp-user", "smtp-test-value")
        sent = client.send_message.call_args
        message = sent.args[0]
        assert message["From"] == "AppKit <noreply@example.com>"
        assert message["Subject"] == "Test"
        assert message.get_content_type() == "text/html"
        assert message.get_content().strip() == "<p>Hello</p>"
        assert sent.kwargs["from_addr"] == "noreply@example.com"
        assert sent.kwargs["to_addrs"] == ["user@example.com"]

    @pytest.mark.asyncio
    async def test_does_not_send_credentials_when_tls_fails(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        provider = _smtp_provider()

        with patch("smtplib.SMTP") as smtp_factory:
            client = smtp_factory.return_value.__enter__.return_value
            client.starttls.side_effect = OSError("private SMTP error details")
            result = await provider.send_email(
                "user@example.com", "Test", "<p>Hello</p>"
            )

        assert result is False
        client.login.assert_not_called()
        client.send_message.assert_not_called()
        assert "private SMTP error details" not in caplog.text


class TestSmtpEmailFavicon:
    @pytest.mark.asyncio
    async def test_embeds_favicon_referenced_by_the_template(
        self, tmp_path: Path
    ) -> None:
        favicon = tmp_path / "favicon.png"
        favicon.write_bytes(b"favicon contents")
        provider = _smtp_provider(favicon)
        template = tmp_path / "logo.html"
        template.write_text('<img src="{{ favicon_url }}" alt="">')
        with patch.object(provider, "_get_template_path", return_value=template):
            body = provider._render_template("logo.html")  # noqa: SLF001

        with patch("smtplib.SMTP") as smtp_factory:
            client = smtp_factory.return_value.__enter__.return_value
            assert await provider.send_email("user@example.com", "Test", body)

        message = client.send_message.call_args.args[0]
        html, image = tuple(message.iter_parts())
        cid = str(image["Content-ID"]).strip("<>")
        assert message.get_content_type() == "multipart/related"
        assert image.get_content_type() == "image/png"
        assert image.get_content_disposition() == "inline"
        assert image.get_payload(decode=True) == b"favicon contents"
        assert f'src="cid:{cid}"' in html.get_content()
