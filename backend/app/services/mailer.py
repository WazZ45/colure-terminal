"""Transactional email delivery service for password resets and email verification.

Supports:
1. Resend HTTP API (`RESEND_API_KEY`)
2. Standard SMTP / STARTTLS / SMTPS (`SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASS`)
3. Safe local/dev fallback logging at INFO level when no provider is configured.

Never exposes reset/verification tokens or delivery internals in HTTP responses.
"""

from __future__ import annotations

from email.message import EmailMessage
import html
import json
import logging
import os
import smtplib
import ssl
from typing import Literal
from urllib.parse import quote
import urllib.error
import urllib.request

logger = logging.getLogger(__name__)

DeliveryTransport = Literal["resend", "smtp", "log"]

_RESEND_API_URL = "https://api.resend.com/emails"
_DEFAULT_MAIL_FROM = "contact@colureterminal.com"
_DEFAULT_PUBLIC_BASE_URL = "https://colureterminal.com"
_TRUTHY_VALUES = frozenset({"1", "true", "yes", "on"})


def _is_production_runtime() -> bool:
    """Return True in production deployments where raw auth tokens must never be logged."""
    if os.getenv("MAILER_LOG_TOKENS", "").strip().lower() in _TRUTHY_VALUES:
        return False
    if os.getenv("LOG_FORMAT", "").strip().lower() == "json":
        return True
    if os.getenv("DATABASE_URL", "").strip().lower().startswith(("postgres://", "postgresql://")):
        return True
    return any(
        os.getenv(var, "").strip().lower() in _TRUTHY_VALUES
        for var in ("RENDER", "REQUIRE_PERSISTENT_DB", "DISABLE_DOCS")
    )


class MailerError(Exception):
    """Raised when a configured upstream mail transport fails."""


class Mailer:
    """Lightweight stdlib-only transactional mailer with Resend, SMTP, and log fallback."""

    def __init__(
        self,
        *,
        resend_api_key: str | None = None,
        smtp_host: str | None = None,
        smtp_port: int | None = None,
        smtp_user: str | None = None,
        smtp_pass: str | None = None,
        mail_from: str | None = None,
        public_base_url: str | None = None,
        timeout_seconds: float = 10.0,
    ) -> None:
        self._resend_api_key = resend_api_key
        self._smtp_host = smtp_host
        self._smtp_port = smtp_port
        self._smtp_user = smtp_user
        self._smtp_pass = smtp_pass
        self._mail_from = mail_from
        self._public_base_url = public_base_url
        self.timeout_seconds = max(1.0, float(timeout_seconds))

    def _resolve_resend_key(self) -> str:
        if self._resend_api_key is not None:
            return self._resend_api_key.strip()
        return os.getenv("RESEND_API_KEY", "").strip()

    def _resolve_smtp_host(self) -> str:
        if self._smtp_host is not None:
            return self._smtp_host.strip()
        return os.getenv("SMTP_HOST", "").strip()

    def _resolve_smtp_port(self) -> int:
        if self._smtp_port is not None:
            return int(self._smtp_port)
        raw = os.getenv("SMTP_PORT", "").strip()
        if not raw:
            return 587
        try:
            return int(raw)
        except ValueError:
            return 587

    def _resolve_smtp_user(self) -> str:
        if self._smtp_user is not None:
            return self._smtp_user.strip()
        return os.getenv("SMTP_USER", "").strip()

    def _resolve_smtp_pass(self) -> str:
        if self._smtp_pass is not None:
            return self._smtp_pass
        return os.getenv("SMTP_PASS", "")

    def _resolve_mail_from(self) -> str:
        if self._mail_from is not None and self._mail_from.strip():
            return self._mail_from.strip()
        return (
            os.getenv("MAIL_FROM", "").strip()
            or os.getenv("CONTACT_EMAIL", "").strip()
            or _DEFAULT_MAIL_FROM
        )

    def _resolve_public_base_url(self) -> str:
        raw = (
            self._public_base_url
            if self._public_base_url is not None
            else os.getenv("PUBLIC_BASE_URL", _DEFAULT_PUBLIC_BASE_URL)
        )
        cleaned = (raw or "").strip().rstrip("/")
        return cleaned or _DEFAULT_PUBLIC_BASE_URL

    def build_password_reset_url(self, reset_token: str) -> str:
        base_url = self._resolve_public_base_url()
        encoded_token = quote(str(reset_token).strip(), safe="")
        return f"{base_url}/?reset_token={encoded_token}"

    def build_email_verification_url(self, verify_token: str) -> str:
        base_url = self._resolve_public_base_url()
        encoded_token = quote(str(verify_token).strip(), safe="")
        return f"{base_url}/?verify_email={encoded_token}"

    def _send_via_resend(
        self,
        *,
        api_key: str,
        mail_from: str,
        to_email: str,
        subject: str,
        text_body: str,
        html_body: str,
    ) -> None:
        payload = json.dumps(
            {
                "from": mail_from,
                "to": [to_email],
                "subject": subject,
                "text": text_body,
                "html": html_body,
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            _RESEND_API_URL,
            data=payload,
            method="POST",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
                "Accept": "application/json",
                "User-Agent": "Colure/1.0",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_seconds) as resp:
                status_code = getattr(resp, "status", 200)
                if status_code >= 400:
                    raise MailerError(f"Resend API returned HTTP {status_code}")
        except urllib.error.HTTPError as exc:
            raise MailerError(f"Resend API HTTP error {exc.code}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise MailerError(f"Resend API network error: {exc}") from exc

    def _send_via_smtp(
        self,
        *,
        host: str,
        port: int,
        user: str,
        password: str,
        mail_from: str,
        to_email: str,
        subject: str,
        text_body: str,
        html_body: str,
    ) -> None:
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = mail_from
        msg["To"] = to_email
        msg.set_content(text_body)
        msg.add_alternative(html_body, subtype="html")

        context = ssl.create_default_context()
        try:
            if port == 465:
                with smtplib.SMTP_SSL(host, port, timeout=self.timeout_seconds, context=context) as server:
                    if user:
                        server.login(user, password)
                    server.send_message(msg)
            else:
                with smtplib.SMTP(host, port, timeout=self.timeout_seconds) as server:
                    server.ehlo()
                    if server.has_extn("starttls"):
                        server.starttls(context=context)
                        server.ehlo()
                    elif user or password:
                        raise MailerError(
                            "SMTP server does not advertise STARTTLS; refusing plaintext authentication."
                        )
                    if user:
                        server.login(user, password)
                    server.send_message(msg)
        except (smtplib.SMTPException, OSError, TimeoutError) as exc:
            raise MailerError(f"SMTP delivery error: {exc}") from exc

    def _dispatch_email(
        self,
        *,
        to_email: str,
        subject: str,
        text_body: str,
        html_body: str,
        log_fallback_msg: str,
        redacted_fallback_msg: str,
    ) -> DeliveryTransport:
        mail_from = self._resolve_mail_from()
        resend_key = self._resolve_resend_key()
        if resend_key:
            self._send_via_resend(
                api_key=resend_key,
                mail_from=mail_from,
                to_email=to_email,
                subject=subject,
                text_body=text_body,
                html_body=html_body,
            )
            return "resend"

        smtp_host = self._resolve_smtp_host()
        if smtp_host:
            self._send_via_smtp(
                host=smtp_host,
                port=self._resolve_smtp_port(),
                user=self._resolve_smtp_user(),
                password=self._resolve_smtp_pass(),
                mail_from=mail_from,
                to_email=to_email,
                subject=subject,
                text_body=text_body,
                html_body=html_body,
            )
            return "smtp"

        if _is_production_runtime():
            logger.warning("%s", redacted_fallback_msg)
        else:
            logger.info("%s", log_fallback_msg)
        return "log"

    def send_password_reset_email(
        self,
        *,
        to_email: str,
        reset_token: str,
        ttl_minutes: int = 30,
    ) -> DeliveryTransport:
        """Send password reset link via Resend, SMTP, or safe INFO log fallback."""
        reset_url = self.build_password_reset_url(reset_token)
        subject = "Reset your Colure password"

        text_body = (
            "You requested a password reset for your Colure account.\n\n"
            f"Reset your password using the link below (valid for {ttl_minutes} minutes):\n"
            f"{reset_url}\n\n"
            "If you did not request this change, you can safely ignore this email."
        )
        esc_url = html.escape(reset_url, quote=True)
        html_body = (
            "<p>You requested a password reset for your Colure account.</p>"
            f"<p><a href=\"{esc_url}\">Reset your password</a> (valid for {int(ttl_minutes)} minutes).</p>"
            "<p>If you did not request this change, you can safely ignore this email.</p>"
        )

        return self._dispatch_email(
            to_email=to_email,
            subject=subject,
            text_body=text_body,
            html_body=html_body,
            log_fallback_msg=(
                f"Password reset requested for {to_email} "
                f"(no mail provider configured); reset link: {reset_url}"
            ),
            redacted_fallback_msg=(
                "Password reset email skipped: no mail provider configured in production "
                "(reset token not logged)."
            ),
        )

    def send_verification_email(
        self,
        *,
        to_email: str,
        verify_token: str,
        ttl_hours: int = 24,
    ) -> DeliveryTransport:
        """Send email verification link via Resend, SMTP, or safe INFO log fallback."""
        verify_url = self.build_email_verification_url(verify_token)
        subject = "Verify your Colure email address"

        text_body = (
            "Welcome to Colure.\n\n"
            f"Please verify your email address using the link below (valid for {ttl_hours} hours):\n"
            f"{verify_url}\n\n"
            "If you did not create this account, you can safely ignore this email."
        )
        esc_url = html.escape(verify_url, quote=True)
        html_body = (
            "<p>Welcome to Colure.</p>"
            f"<p><a href=\"{esc_url}\">Verify your email address</a> (valid for {int(ttl_hours)} hours).</p>"
            "<p>If you did not create this account, you can safely ignore this email.</p>"
        )

        return self._dispatch_email(
            to_email=to_email,
            subject=subject,
            text_body=text_body,
            html_body=html_body,
            log_fallback_msg=(
                f"Email verification requested for {to_email} "
                f"(no mail provider configured); verification link: {verify_url}"
            ),
            redacted_fallback_msg=(
                "Email verification skipped: no mail provider configured in production "
                "(verification token not logged)."
            ),
        )
