"""
Outgoing email through the mail server saved in Payments, SMS & email > Email.

    send_email("Subject", "Plain text", ["someone@example.com"], html_message="<p>…</p>")

When no mail server is switched on there, Django's own EMAIL_* settings are
used (the console in development, SMTP from .env in production), so nothing
changes for a server that is still configured through .env.
"""
import logging
import smtplib
from email.utils import formataddr

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.core.mail import BadHeaderError, EmailMultiAlternatives, get_connection

log = logging.getLogger("apps.mail")


class MailError(RuntimeError):
    pass


def from_address(cfg) -> str:
    return formataddr((cfg.from_name, cfg.from_email)) if cfg.from_name else cfg.from_email


def connection_for(cfg):
    """An SMTP connection for saved settings. SMTP_EMAIL_BACKEND lets the tests capture mail instead."""
    return get_connection(
        getattr(settings, "SMTP_EMAIL_BACKEND", "django.core.mail.backends.smtp.EmailBackend"),
        host=cfg.host, port=cfg.port, username=cfg.username or None, password=cfg.secret() or None,
        use_tls=cfg.security == "TLS", use_ssl=cfg.security == "SSL", timeout=20,
    )


def send_email(subject, body, recipients, *, html_message=None, cfg=None):
    """
    Send one email. Uses cfg when given (the admin test button), else the active
    saved settings, else Django's defaults. Raises MailError when sending fails.
    """
    if cfg is None:
        from .services import active_mail

        cfg = active_mail()
    try:
        if cfg is not None:
            connection, sender = connection_for(cfg), from_address(cfg)
            reply_to = [cfg.reply_to] if cfg.reply_to else None
        else:
            connection, sender, reply_to = None, settings.DEFAULT_FROM_EMAIL, None
        msg = EmailMultiAlternatives(subject, body, sender, list(recipients), connection=connection,
                                     reply_to=reply_to)
        if html_message:
            msg.attach_alternative(html_message, "text/html")
        msg.send()
    except (smtplib.SMTPException, OSError, ImproperlyConfigured, BadHeaderError) as exc:
        log.error("Email to %s failed: %s", ", ".join(recipients), exc)
        raise MailError(_explain(exc)) from exc


def _explain(exc) -> str:
    """A short reason an administrator can act on."""
    if isinstance(exc, smtplib.SMTPAuthenticationError):
        return "The mail server refused the username or password."
    if isinstance(exc, smtplib.SMTPSenderRefused):
        return "The mail server refused the sender address. Use an address this account may send from."
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        return "The mail server refused the recipient address."
    if isinstance(exc, (smtplib.SMTPServerDisconnected, smtplib.SMTPConnectError)):
        return "The mail server closed the connection. Check the port and security setting."
    if isinstance(exc, (ImproperlyConfigured, BadHeaderError)):
        return str(exc)
    if isinstance(exc, OSError):
        return f"Couldn't reach the mail server: {exc}"
    return f"The mail server answered: {exc}"
