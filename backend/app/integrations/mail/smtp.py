"""SMTP adapter for the local mail catcher (ADR-0019).

Standard-library `smtplib` in a worker thread, so no dependency and no blocked event loop. It
connects only to the configured catcher host (validated as local in settings), never uses
credentials or TLS, and rejects header injection. Provider exceptions never leave this module.
"""

from __future__ import annotations

import asyncio
import smtplib
from email.message import EmailMessage as MimeMessage

from app.integrations.mail.port import EmailMessage, PermanentEmailError, TransientEmailError

MAX_SUBJECT_LENGTH = 200
MAX_ADDRESS_LENGTH = 254


def build_mime(message: EmailMessage, sender: str) -> MimeMessage:
    """A plain-text message; raises `PermanentEmailError` for anything that could inject headers."""
    for value in (sender, message.to, message.subject):
        if any(ch in value for ch in "\r\n\0"):
            raise PermanentEmailError("invalid header value")
    if len(message.to) > MAX_ADDRESS_LENGTH or "@" not in message.to or " " in message.to:
        raise PermanentEmailError("invalid recipient")
    mime = MimeMessage()
    mime["From"] = sender
    mime["To"] = message.to
    mime["Subject"] = message.subject[:MAX_SUBJECT_LENGTH]
    mime.set_content(message.body, charset="utf-8")
    return mime


class SmtpEmailSender:
    def __init__(self, host: str, port: int, sender: str, timeout_seconds: float = 10.0) -> None:
        self._host, self._port = host, port
        self._sender = sender
        self._timeout = timeout_seconds

    async def send(self, message: EmailMessage) -> None:
        mime = build_mime(message, self._sender)
        await asyncio.to_thread(self._deliver, mime)

    def _deliver(self, mime: MimeMessage) -> None:
        try:
            with smtplib.SMTP(self._host, self._port, timeout=self._timeout) as client:
                client.send_message(mime)
        except smtplib.SMTPRecipientsRefused as error:
            codes = [code for code, _ in error.recipients.values()]
            if codes and all(400 <= code < 500 for code in codes):
                raise TransientEmailError("temporary SMTP failure") from error
            raise PermanentEmailError("message rejected") from error
        except smtplib.SMTPResponseException as error:
            if 400 <= error.smtp_code < 500:
                raise TransientEmailError("temporary SMTP failure") from error
            raise PermanentEmailError("message rejected") from error
        except (smtplib.SMTPException, OSError) as error:
            raise TransientEmailError("mail catcher unreachable") from error
