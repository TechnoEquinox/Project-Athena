# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Connor Bailey

"""Sends one email through SMTP. Outgoing only: Athena never reads mail."""

import re
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid

from flask import current_app

TIMEOUT_SECONDS = 20
# The domain is dot-separated labels that cannot contain a dot themselves, so the pattern has
# exactly one way to match and cannot backtrack badly on long input. \Z (not $) so that a
# trailing newline is not accepted.
ADDRESS = re.compile(r"^[^@\s<>,;]+@[^@\s<>,;.]+(?:\.[^@\s<>,;.]+)+\Z")


class EmailError(Exception):
    """The email could not be sent. permanent=True means trying again will not help."""

    def __init__(self, message: str, *, permanent: bool = False):
        super().__init__(message)
        self.permanent = permanent


def valid_address(address: str | None) -> bool:
    return bool(address) and len(address) <= 254 and bool(ADDRESS.match(address))


def smtp_configured() -> bool:
    cfg = current_app.config
    return bool(cfg.get("SMTP_HOST")) and valid_address(cfg.get("SMTP_FROM"))


def _connect(cfg):
    host, port, security = cfg["SMTP_HOST"], cfg["SMTP_PORT"], cfg["SMTP_SECURITY"]
    if security == "ssl":
        server = smtplib.SMTP_SSL(host, port, timeout=TIMEOUT_SECONDS, context=ssl.create_default_context())
    else:
        server = smtplib.SMTP(host, port, timeout=TIMEOUT_SECONDS)
    try:
        server.ehlo()
        if security == "starttls":
            server.starttls(context=ssl.create_default_context())
            server.ehlo()
        if cfg.get("SMTP_USERNAME"):
            server.login(cfg["SMTP_USERNAME"], cfg.get("SMTP_PASSWORD", ""))
    except Exception:
        server.close()
        raise
    return server


def send_email(to: str, subject: str, html_body: str, text_body: str, *, from_name: str, reply_to: str | None) -> None:
    """Send one message, or raise EmailError."""
    cfg = current_app.config
    if not smtp_configured():
        raise EmailError("Email is not set up on this server (SMTP settings are missing).")
    if not valid_address(to):
        raise EmailError("That is not a valid email address.", permanent=True)

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = formataddr((from_name, cfg["SMTP_FROM"])) if from_name else cfg["SMTP_FROM"]
    msg["To"] = to
    if reply_to and valid_address(reply_to):
        msg["Reply-To"] = reply_to
    msg["Date"] = formatdate(localtime=False)
    msg["Message-ID"] = make_msgid(domain=cfg["SMTP_FROM"].rsplit("@", 1)[-1])
    msg["Auto-Submitted"] = "auto-generated"
    msg.set_content(text_body)
    msg.add_alternative(html_body, subtype="html")

    try:
        server = _connect(cfg)
        try:
            server.send_message(msg)
        finally:
            try:
                server.quit()
            except Exception:
                server.close()
    except smtplib.SMTPRecipientsRefused as exc:
        raise EmailError("The mail server rejected the recipient address.", permanent=True) from exc
    except smtplib.SMTPAuthenticationError as exc:
        raise EmailError("The mail server refused the username or password.") from exc
    except smtplib.SMTPException as exc:
        raise EmailError(f"The mail server reported an error: {exc}") from exc
    except (OSError, ssl.SSLError) as exc:
        raise EmailError(f"Could not reach the mail server: {exc}") from exc
    except ValueError as exc:   # e.g. a header the email library refuses
        raise EmailError(f"The message could not be built: {exc}", permanent=True) from exc