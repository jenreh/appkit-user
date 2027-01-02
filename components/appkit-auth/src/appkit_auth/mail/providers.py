"""Email service for password reset and account approval emails."""

import asyncio
import logging
import smtplib
import ssl
from abc import ABC, abstractmethod
from datetime import UTC, datetime
from email.headerregistry import Address
from email.message import EmailMessage
from pathlib import Path
from typing import Any, override

from jinja2 import Environment, FileSystemLoader, select_autoescape

from appkit_auth.configuration import (
    AuthConfiguration,
    AzureEmailConfig,
    EmailProvider,
    MockEmailConfig,
    ResendEmailConfig,
    SmtpEmailConfig,
    get_auth_config,
)
from appkit_auth.passwords import PasswordResetType

logger = logging.getLogger(__name__)


type EmailConfigType = (
    ResendEmailConfig | AzureEmailConfig | SmtpEmailConfig | MockEmailConfig
)

_DEFAULT_TEMPLATES_DIR = Path(__file__).parent / "templates"
_FAVICON_CONTENT_ID = "host-favicon@appkit"
_FAVICON_URL = f"cid:{_FAVICON_CONTENT_ID}"


class EmailProviderBase(ABC):
    """Abstract base class for email providers."""

    def __init__(self, config: EmailConfigType):
        self.config = config

    @abstractmethod
    async def send_email(self, to_email: str, subject: str, html_body: str) -> bool:
        """Send an email to the specified recipient."""

    def _get_template_path(self, filename: str) -> Path:
        """Resolve template path from configuration or default location.

        A configured templates_dir that lacks the file falls back to the
        bundled template, so apps with custom templates keep working when a
        new email type is added.
        """
        config = get_auth_config()
        default_path = _DEFAULT_TEMPLATES_DIR / filename
        custom_dir = config.password_reset.templates_dir
        if custom_dir is None:
            return default_path
        custom_path = custom_dir / filename
        return custom_path if custom_path.exists() else default_path

    def _render_template(self, template_file: str, **context: Any) -> str:
        """Load and render a Jinja2 template."""
        try:
            template_path = self._get_template_path(template_file)
            env = Environment(
                loader=FileSystemLoader(template_path.parent),
                autoescape=select_autoescape(["html", "xml"]),
            )
            context.setdefault("brand_name", self.config.from_name)
            return env.get_template(template_path.name).render(**context)
        except Exception as e:
            logger.error("Failed to render template '%s': %s", template_file, e)
            raise

    async def send_password_reset_email(
        self,
        to_email: str,
        reset_link: str,
        user_name: str,
        reset_type: PasswordResetType = PasswordResetType.USER_INITIATED,
    ) -> bool:
        """Send a password reset email."""
        template_file = (
            "password_reset_admin_forced.html"
            if reset_type == PasswordResetType.ADMIN_FORCED
            else "password_reset_user_initiated.html"
        )

        try:
            config = get_auth_config()
            logo_url = config.public_base_url
            html_body = self._render_template(
                template_file,
                reset_url=reset_link,
                user_name=user_name,
                year=datetime.now(UTC).year,
                logo_url=logo_url,
            )

            subject = "Passwort zurücksetzen | AppKit"
            return await self.send_email(to_email, subject, html_body)

        except Exception as e:
            logger.exception("Failed to send password reset email: %s", e)
            return False

    async def send_login_approval(
        self,
        to_email: str,
        *,
        passkey_url: str,
        password_url: str,
        timeout_minutes: int,
    ) -> bool:
        """Send the available actions for one sign-in attempt."""
        try:
            html_body = self._render_template(
                "login_approval.html",
                passkey_url=passkey_url,
                password_url=password_url,
                timeout_minutes=timeout_minutes,
            )
            return await self.send_email(
                to_email, f"Anmeldung bestätigen | {self.config.from_name}", html_body
            )
        except Exception:
            logger.warning("Could not send sign-in approval email")
            return False

    async def send_security_notice(
        self, to_email: str, user_name: str, notice: str
    ) -> bool:
        """Tell a user about a change of the ways to sign in.

        Returns:
            True if the email was sent; False on any failure (never raises).
        """
        try:
            html_body = self._render_template(
                "security_notice.html",
                user_name=user_name,
                notice=notice,
                year=datetime.now(UTC).year,
                logo_url=get_auth_config().public_base_url,
            )
            return await self.send_email(
                to_email, "Sicherheitshinweis zu deinem Konto | AppKit", html_body
            )
        except Exception as e:
            logger.warning("Failed to send security notice: %s", e)
            return False

    async def send_new_user_pending_email(
        self,
        to_email: str,
        admin_name: str,
        user_name: str,
        user_email: str,
        admin_url: str,
    ) -> bool:
        """Tell an admin that a new user awaits approval.

        Returns:
            True if the email was sent; False on any failure (never raises).
        """
        try:
            config = get_auth_config()
            html_body = self._render_template(
                "new_user_pending_approval.html",
                admin_name=admin_name,
                user_name=user_name,
                user_email=user_email,
                admin_url=admin_url,
                year=datetime.now(UTC).year,
                logo_url=config.public_base_url,
            )
            subject = "Neuer Benutzer wartet auf Freigabe | AppKit"
            return await self.send_email(to_email, subject, html_body)

        except Exception as e:
            logger.warning("Failed to send pending-approval email: %s", e)
            return False


class ResendEmailProvider(EmailProviderBase):
    """Email provider using Resend API."""

    def __init__(self, config: ResendEmailConfig):
        super().__init__(config)
        self.config: ResendEmailConfig = config

    async def send_email(self, to_email: str, subject: str, html_body: str) -> bool:
        try:
            import httpx2  # noqa: PLC0415

            url = "https://api.resend.com/emails"
            headers = {
                "Authorization": f"Bearer {self.config.api_key.get_secret_value()}",
                "Content-Type": "application/json",
            }
            payload = {
                "from": f"{self.config.from_name} <{self.config.from_email}>",
                "to": [to_email],
                "subject": subject,
                "html": html_body,
            }

            async with httpx2.AsyncClient() as client:
                response = await client.post(
                    url, headers=headers, json=payload, timeout=30.0
                )

                if response.status_code == 200:  # noqa: PLR2004
                    logger.info("Email sent successfully via Resend to %s", to_email)
                    return True

                logger.error(
                    "Failed to send email via Resend: %s %s",
                    response.status_code,
                    response.text,
                )
                return False

        except ImportError:
            logger.error("httpx2 is required for Resend provider but not installed.")
            return False
        except Exception as e:
            logger.exception("Error sending email via Resend: %s", e)
            return False


class AzureEmailProvider(EmailProviderBase):
    """Email provider using Azure Communication Services."""

    def __init__(self, config: AzureEmailConfig):
        super().__init__(config)
        self.config: AzureEmailConfig = config

    async def send_email(self, to_email: str, subject: str, html_body: str) -> bool:
        """Send email using Azure Communication Services."""
        try:
            from azure.communication.email import EmailClient  # noqa: PLC0415

            client = EmailClient.from_connection_string(  # ty: ignore[missing-union-attribute]
                self.config.connection_string.get_secret_value()
            )
            message = {
                "senderAddress": self.config.from_email,
                "recipients": {"to": [{"address": to_email}]},
                "content": {"subject": subject, "html": html_body},
            }

            # The ACS SDK is synchronous and `poller.result()` polls the
            # operation to completion, so running it inline would block the
            # event loop for the whole send. Push it onto a worker thread.
            def _send() -> object:
                poller = client.begin_send(message)
                return poller.result()

            result = await asyncio.to_thread(_send)

            if result:
                logger.info("Email sent successfully via Azure to %s", to_email)
                return True

            logger.error("Failed to send email via Azure: No result returned")
            return False

        except ImportError:
            logger.error("azure-communication-email is required for Azure provider.")
            return False
        except Exception as e:
            logger.exception("Error sending email via Azure: %s", e)
            return False


class SmtpEmailProvider(EmailProviderBase):
    """Send HTML email via authenticated SMTP with certificate-verified STARTTLS."""

    def __init__(self, config: SmtpEmailConfig):
        super().__init__(config)
        self.config: SmtpEmailConfig = config

    @override
    def _render_template(self, template_file: str, **context: Any) -> str:
        if self.config.inline_favicon:
            context.setdefault("favicon_url", _FAVICON_URL)
        return super()._render_template(template_file, **context)

    @override
    async def send_email(self, to_email: str, subject: str, html_body: str) -> bool:
        try:
            await asyncio.to_thread(self._send, to_email, subject, html_body)
        except (OSError, ValueError) as error:
            logger.warning("SMTP delivery failed (%s)", type(error).__name__)
            return False
        return True

    def _send(self, to_email: str, subject: str, html_body: str) -> None:
        message = EmailMessage()
        message["From"] = Address(
            display_name=self.config.from_name, addr_spec=self.config.from_email
        )
        message["To"] = Address(addr_spec=to_email)
        message["Subject"] = subject
        message.set_content(html_body, subtype="html")
        if self.config.inline_favicon and _FAVICON_URL in html_body:
            message.add_related(
                self.config.inline_favicon.read_bytes(),
                maintype="image",
                subtype="png",
                cid=f"<{_FAVICON_CONTENT_ID}>",
                disposition="inline",
            )
        with smtplib.SMTP(self.config.host, self.config.port, timeout=10) as client:
            client.starttls(context=ssl.create_default_context())
            client.login(
                self.config.username.get_secret_value(),
                self.config.password.get_secret_value(),
            )
            client.send_message(
                message, from_addr=self.config.from_email, to_addrs=[to_email]
            )


class MockEmailProvider(EmailProviderBase):
    """Mock email provider for development/testing."""

    def __init__(self, config: MockEmailConfig):
        super().__init__(config)
        self.config: MockEmailConfig = config

    @override
    async def send_login_approval(
        self,
        to_email: str,
        *,
        passkey_url: str,
        password_url: str,
        timeout_minutes: int,
    ) -> bool:
        logger.info("Mock sign-in approval email accepted")
        return True

    @override
    async def send_password_reset_email(
        self,
        to_email: str,
        reset_link: str,
        user_name: str,
        reset_type: PasswordResetType = PasswordResetType.USER_INITIATED,
    ) -> bool:
        """Also log the link, because nobody receives the email."""
        logger.debug("Password reset URL (mock): %s", reset_link)
        return await super().send_password_reset_email(
            to_email, reset_link, user_name, reset_type
        )

    async def send_email(self, to_email: str, subject: str, html_body: str) -> bool:
        """Mock email sending by logging to console."""
        logger.info("=" * 80)
        logger.info("MOCK EMAIL SENT")
        logger.info("To: %s", to_email)
        logger.info("From: %s <%s>", self.config.from_name, self.config.from_email)
        logger.info("Subject: %s", subject)
        logger.info("-" * 80)
        logger.info("Body (first 200 chars):")
        logger.info("%s...", html_body[:200])
        logger.info("=" * 80)
        return True


class EmailServiceFactory:
    """Factory for creating email provider instances."""

    @staticmethod
    def create_provider(
        config: AuthConfiguration,
    ) -> EmailProviderBase | None:
        """Create an email provider based on configuration."""
        if not config.email_provider:
            logger.warning("No email provider configured")
            return None

        provider_config = config.email_provider

        match provider_config.provider:
            case EmailProvider.RESEND:
                logger.info("Initializing Resend email provider")
                return ResendEmailProvider(provider_config)
            case EmailProvider.AZURE:
                logger.info("Initializing Azure email provider")
                return AzureEmailProvider(provider_config)
            case EmailProvider.SMTP:
                logger.info("Initializing SMTP email provider")
                return SmtpEmailProvider(provider_config)
            case EmailProvider.MOCK:
                logger.info("Initializing Mock email provider")
                return MockEmailProvider(provider_config)
            case _:
                logger.error("Unknown email provider: %s", provider_config.provider)
                return None


def get_email_service() -> EmailProviderBase | None:
    """Get the configured email service instance.

    Returns:
        EmailProviderBase instance or None if not configured
    """
    config = get_auth_config()
    return EmailServiceFactory.create_provider(config)
