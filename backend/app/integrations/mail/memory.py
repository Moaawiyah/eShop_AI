"""Deterministic email fakes: a recording sender for tests and the disabled sender."""

from __future__ import annotations

from app.integrations.mail.port import EmailMessage, PermanentEmailError, TransientEmailError


class MemoryEmailSender:
    """Records messages; `fail_with` (a list of errors) makes the next sends fail in order."""

    def __init__(self, fail_with: list[Exception] | None = None) -> None:
        self.sent: list[EmailMessage] = []
        self.fail_with = fail_with or []

    async def send(self, message: EmailMessage) -> None:
        if self.fail_with:
            raise self.fail_with.pop(0)
        self.sent.append(message)


class DisabledEmailSender:
    """Used when no mail catcher is configured: every send is rejected for good."""

    async def send(self, message: EmailMessage) -> None:
        raise PermanentEmailError("email delivery is disabled")


__all__ = ["DisabledEmailSender", "MemoryEmailSender", "TransientEmailError"]
