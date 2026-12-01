"""Outgoing e-mail (password reset). Requires SMTP_* settings."""

from __future__ import annotations

import logging
import smtplib
import ssl
from email.message import EmailMessage

from app.config import Settings

logger = logging.getLogger(__name__)


def send_password_reset(settings: Settings, to_address: str, reset_link: str) -> bool:
    if not settings.email_enabled:
        if not settings.is_production:
            # Development convenience only: the link is printed to the local server console.
            logger.warning(
                "SMTP not configured. Development password-reset link for %s: %s", to_address, reset_link
            )
        return False
    message = EmailMessage()
    message["Subject"] = "Reset your ResearchPilot AI password"
    message["From"] = settings.smtp_from
    message["To"] = to_address
    message.set_content(
        "A password reset was requested for your ResearchPilot AI account.\n\n"
        f"Open this link within {settings.password_reset_minutes} minutes to choose a new password:\n"
        f"{reset_link}\n\nIf you did not request this, you can ignore this e-mail."
    )
    try:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15) as smtp:
            if settings.smtp_starttls:
                smtp.starttls(context=ssl.create_default_context())
            password = settings.secret_value("smtp_password")
            if settings.smtp_username and password:
                smtp.login(settings.smtp_username, password)
            smtp.send_message(message)
        return True
    except (OSError, smtplib.SMTPException):
        logger.exception("failed to send password reset e-mail")
        return False
