"""Notification ports (ADR-0003, ADR-0019): the email sender and the secret sealer.

The email adapters live in `app.integrations.mail`; the platform component depends on this
port only. Failures are translated to the two error types so the job runner can decide
between a retry and the dead-letter queue.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


class EmailDeliveryError(Exception):
    """Base of sender failures; the message never contains addresses or message text."""


class TransientEmailError(EmailDeliveryError):
    """Connection problems and 4xx replies: worth retrying."""


class PermanentEmailError(EmailDeliveryError):
    """Rejected message or address (5xx), invalid headers: retrying cannot help."""


@dataclass(frozen=True, slots=True)
class EmailMessage:
    to: str
    subject: str
    body: str  # plain text only


class EmailSender(Protocol):
    async def send(self, message: EmailMessage) -> None: ...


class Sealer(Protocol):
    """Encrypts short secrets that must wait in the database (for example a reset link)."""

    def seal(self, plaintext: str) -> str: ...

    def unseal(self, sealed: str) -> str: ...
