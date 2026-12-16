"""Email adapters against the shared contract, plus SMTP specifics (ADR-0019).

The SMTP adapter talks to a tiny loopback stub server (marked `loopback`); nothing leaves the
machine. Real recorded transcripts are not needed: the protocol exchange is the stub itself.
"""

from __future__ import annotations

import socket
import threading
from collections.abc import Iterator
from typing import Any

import pytest

from app.core.settings import Settings
from app.integrations.mail.memory import DisabledEmailSender, MemoryEmailSender
from app.integrations.mail.port import (
    EmailMessage,
    EmailSender,
    PermanentEmailError,
    TransientEmailError,
)
from app.integrations.mail.smtp import SmtpEmailSender, build_mime
from app.integrations.registry import build_email_sender

pytestmark = pytest.mark.anyio
MESSAGE = EmailMessage("ada@example.com", "Hello", "Plain body\n")


class EmailSenderContract:
    @pytest.fixture
    def adapter(self) -> Any:  # pragma: no cover - overridden
        raise NotImplementedError

    async def test_a_valid_message_is_accepted(self, adapter: EmailSender) -> None:
        await adapter.send(MESSAGE)


class StubSmtp:
    """One-connection-at-a-time SMTP server on 127.0.0.1 that records DATA."""

    def __init__(self, reply_to_rcpt: bytes = b"250 ok") -> None:
        self.messages: list[str] = []
        self.reply_to_rcpt = reply_to_rcpt
        self._server = socket.create_server(("127.0.0.1", 0))
        self.port = self._server.getsockname()[1]
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _serve(self) -> None:
        while True:
            try:
                conn, _ = self._server.accept()
            except OSError:
                return
            with conn, conn.makefile("rwb") as stream:
                self._session(stream)

    def _session(self, stream: Any) -> None:
        def say(line: bytes) -> None:
            stream.write(line + b"\r\n")
            stream.flush()

        say(b"220 stub")
        for raw in stream:
            command = raw.strip().upper()
            if command.startswith((b"EHLO", b"HELO")):
                say(b"250 stub")
            elif command.startswith(b"RCPT"):
                say(self.reply_to_rcpt)
            elif command == b"DATA":
                say(b"354 go")
                lines = []
                for data_line in stream:
                    if data_line == b".\r\n":
                        break
                    lines.append(data_line.decode())
                self.messages.append("".join(lines))
                say(b"250 queued")
            elif command == b"QUIT":
                say(b"221 bye")
                return
            else:
                say(b"250 ok")

    def close(self) -> None:
        self._server.close()


@pytest.fixture
def stub() -> Iterator[StubSmtp]:
    server = StubSmtp()
    yield server
    server.close()


class TestMemoryEmailSender(EmailSenderContract):
    @pytest.fixture
    def adapter(self) -> MemoryEmailSender:
        return MemoryEmailSender()

    async def test_messages_are_recorded_and_failures_are_scripted(self) -> None:
        sender = MemoryEmailSender([TransientEmailError("x")])
        with pytest.raises(TransientEmailError):
            await sender.send(MESSAGE)
        await sender.send(MESSAGE)
        assert sender.sent == [MESSAGE]


@pytest.mark.loopback
class TestSmtpEmailSender(EmailSenderContract):
    @pytest.fixture
    def adapter(self, stub: StubSmtp) -> SmtpEmailSender:
        return SmtpEmailSender("127.0.0.1", stub.port, "no-reply@eshop.local", 5)

    async def test_header_injection_is_permanently_rejected(self, adapter: SmtpEmailSender) -> None:
        for bad in (
            EmailMessage("a@example.com\r\nBcc: x@example.com", "s", "b"),
            EmailMessage("a@example.com", "s\nBcc: x@example.com", "b"),
            EmailMessage("not an address", "s", "b"),
        ):
            with pytest.raises(PermanentEmailError):
                await adapter.send(bad)

    async def test_the_message_reaches_the_server_as_plain_text(
        self, adapter: SmtpEmailSender, stub: StubSmtp
    ) -> None:
        await adapter.send(MESSAGE)
        (raw,) = stub.messages
        assert "To: ada@example.com" in raw
        assert "From: no-reply@eshop.local" in raw
        assert "Subject: Hello" in raw
        assert "text/plain" in raw
        assert "text/html" not in raw


@pytest.mark.loopback
async def test_a_refused_recipient_is_permanent_and_a_busy_server_is_transient() -> None:
    for reply, error in (
        (b"550 no such user", PermanentEmailError),
        (b"451 later", TransientEmailError),
    ):
        server = StubSmtp(reply)
        try:
            sender = SmtpEmailSender("127.0.0.1", server.port, "no-reply@eshop.local", 5)
            with pytest.raises(error):
                await sender.send(MESSAGE)
        finally:
            server.close()


@pytest.mark.loopback
async def test_an_unreachable_server_is_transient() -> None:
    probe = socket.create_server(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    with pytest.raises(TransientEmailError):
        await SmtpEmailSender("127.0.0.1", port, "no-reply@eshop.local", 2).send(MESSAGE)


async def test_the_disabled_sender_rejects_for_good() -> None:
    with pytest.raises(PermanentEmailError):
        await DisabledEmailSender().send(MESSAGE)


def test_the_registry_picks_smtp_only_when_a_local_catcher_is_configured() -> None:
    off = Settings(_env_file=None)
    assert isinstance(build_email_sender(off), DisabledEmailSender)
    on = Settings(_env_file=None, mail_catcher_host="mailpit")
    assert isinstance(build_email_sender(on), SmtpEmailSender)


def test_mime_is_plain_text_and_the_subject_is_bounded() -> None:
    mime = build_mime(EmailMessage("a@example.com", "s" * 500, "body"), "no-reply@eshop.local")
    assert mime.get_content_type() == "text/plain"
    assert len(mime["Subject"]) == 200


async def test_the_test_suite_cannot_reach_the_network() -> None:
    """Without the `loopback` marker even 127.0.0.1 is blocked: no accidental delivery."""
    with pytest.raises(Exception, match="blocked"):
        await SmtpEmailSender("127.0.0.1", 1025, "no-reply@eshop.local", 2).send(MESSAGE)
