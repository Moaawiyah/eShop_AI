"""`send_notification` under crashes, lease expiry, retries and concurrency (SHOP-052).

Guarantee: after a recorded `sent` the message is never sent again; two executions never send the
same row at the same time; a stale execution cannot send. Residual: a crash after the SMTP server
accepted the message but before the commit sends it once more (at least once).
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from datetime import timedelta

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import Engine, text

from app.core.settings import Settings
from app.database.engine import Database
from app.integrations.mail.memory import MemoryEmailSender
from app.integrations.mail.port import EmailMessage, TransientEmailError
from app.platform.jobs import JobHandler, JobRegistry, JobStatus, LeaseLostError, TransientJobError
from app.platform.notifications import (
    JOB_SEND_NOTIFICATION,
    Channel,
    FernetSealer,
    NotificationManager,
    send_notification_handler,
)
from tests.integration.idempotency_support import (
    ProcessCrash,
    as_worker,
    context_of,
    crash_after,
    expire_and_reclaim,
    take_over,
)
from tests.integration.jobs_support import FakeClock, Harness, insert_user

pytestmark = pytest.mark.anyio
SEALER = FernetSealer([Fernet.generate_key().decode()])


class CrashingSender(MemoryEmailSender):
    """Records the message (the SMTP server accepted it), then the process dies."""

    def __init__(self) -> None:
        super().__init__()
        self.crash_next = False

    async def send(self, message: EmailMessage) -> None:
        await super().send(message)
        if self.crash_next:
            self.crash_next = False
            raise ProcessCrash


class SlowSender(MemoryEmailSender):
    """Blocks inside `send` until released, to hold a delivery open."""

    def __init__(self) -> None:
        super().__init__()
        self.entered, self.release = asyncio.Event(), asyncio.Event()

    async def send(self, message: EmailMessage) -> None:
        self.entered.set()
        await self.release.wait()
        await super().send(message)


class Rig:
    def __init__(self, database: Database, sender: MemoryEmailSender) -> None:
        self.clock = FakeClock()
        self.harness = Harness(database, self.clock)
        self.sender = sender
        self.handler = send_notification_handler(
            database.sessions, sender, SEALER, max_age=timedelta(hours=1), clock=self.clock
        )
        self.harness.handle(JOB_SEND_NOTIFICATION, self.handler)

    def use(self, handler: JobHandler) -> None:
        """Replace the registered handler (the worker reads the registry on each job)."""
        self.harness.registry = JobRegistry()
        self.harness.registry.register(JOB_SEND_NOTIFICATION, handler)

    async def queue_email(self) -> None:
        manager = NotificationManager(self.harness.queue, SEALER, email_enabled=True)
        async with self.harness.sessions() as session:
            user_id = await insert_user(session)
            await manager.notify(
                session,
                user_id=user_id,
                template="password_changed",
                data={"name": "Ops"},
                channels=[Channel.EMAIL],
                recipient_email="ops@example.test",
                secrets={"extra": "s3cret"},
            )
            await session.commit()

    def state(self, engine: Engine) -> tuple[str, int, bool]:
        sql = "SELECT status, attempts, sealed_data IS NOT NULL FROM notifications"
        with engine.connect() as conn:
            return tuple(conn.execute(text(sql)).one())  # type: ignore[return-value]


@pytest.fixture
async def database(clean_tables: Engine, database_settings: Settings) -> AsyncIterator[Database]:
    database = Database(database_settings)
    try:
        yield database
    finally:
        await database.dispose()


async def test_a_crash_before_the_commit_loses_nothing_and_sends_once(
    database: Database, clean_tables: Engine
) -> None:
    sender = CrashingSender()
    rig = Rig(database, sender)
    await rig.queue_email()
    sender.fail_with = [RuntimeError("process died while sending")]  # (a) before the commit
    worker = rig.harness.worker()
    assert await worker.run_once() is True  # the runner records a transient failure
    assert rig.state(clean_tables) == ("pending", 0, True)  # rolled back, secrets kept
    rig.clock.advance(seconds=300)
    assert await worker.run_once() is True
    assert rig.state(clean_tables) == ("sent", 1, False)
    assert len(sender.sent) == 1


async def test_a_crash_after_the_commit_is_not_sent_again_when_the_job_is_reclaimed(
    database: Database, clean_tables: Engine
) -> None:
    rig = Rig(database, MemoryEmailSender())
    await rig.queue_email()
    rig.use(crash_after(rig.handler))  # (b) the process dies after the commit
    worker = rig.harness.worker("w1")
    with pytest.raises(ProcessCrash):
        await worker.run_once()
    assert rig.state(clean_tables) == ("sent", 1, False)
    await expire_and_reclaim(rig.harness)
    rig.use(rig.handler)
    assert await rig.harness.worker("w2").run_once() is True
    assert len(rig.sender.sent) == 1  # the reclaimed execution found the row already sent
    detail = await rig.harness.detail(1)
    assert detail.job.status == JobStatus.SUCCEEDED
    assert [a.outcome for a in detail.attempts] == ["lease_expired", "succeeded"]


async def test_the_smtp_window_is_at_least_once(database: Database, clean_tables: Engine) -> None:
    sender = CrashingSender()
    rig = Rig(database, sender)
    await rig.queue_email()
    sender.crash_next = True  # the server accepted the message, the process died before the commit
    with pytest.raises(ProcessCrash):
        await rig.harness.worker("w1").run_once()
    assert rig.state(clean_tables) == ("pending", 0, True)
    await expire_and_reclaim(rig.harness)
    assert await rig.harness.worker("w2").run_once() is True
    assert len(sender.sent) == 2  # documented residual: the same message is delivered twice
    assert rig.state(clean_tables) == ("sent", 1, False)  # and never a third time


async def test_a_transient_failure_is_retried_and_sent_exactly_once(
    database: Database, clean_tables: Engine
) -> None:
    sender = MemoryEmailSender([TransientEmailError("down")])
    rig = Rig(database, sender)
    await rig.queue_email()
    worker = rig.harness.worker()
    await worker.run_once()
    assert rig.state(clean_tables) == ("pending", 1, True)
    rig.clock.advance(seconds=300)
    await worker.run_once()
    rig.clock.advance(seconds=300)
    assert await worker.run_once() is False
    assert rig.state(clean_tables) == ("sent", 2, False)
    assert len(sender.sent) == 1


async def test_two_concurrent_executions_send_the_row_once(
    database: Database, clean_tables: Engine
) -> None:
    sender = SlowSender()
    rig = Rig(database, sender)
    await rig.queue_email()
    job = await rig.harness.repository.claim("w1", timedelta(seconds=30))
    assert job is not None
    context = context_of(job, "")  # unfenced: both executions try the same row directly
    first = asyncio.create_task(rig.handler(context))
    await sender.entered.wait()
    with pytest.raises(TransientJobError):  # the row is locked by the delivery in progress
        await rig.handler(context)
    sender.release.set()
    result = await first
    assert result is not None
    assert result.summary == {"outcome": "sent"}
    assert len(sender.sent) == 1
    assert (await rig.handler(context)) is not None
    assert len(sender.sent) == 1


async def test_a_stale_execution_sends_nothing_after_the_takeover(
    database: Database, clean_tables: Engine
) -> None:
    rig = Rig(database, MemoryEmailSender())
    await rig.queue_email()
    stale = await rig.harness.repository.claim("old", timedelta(seconds=30))
    assert stale is not None
    fresh = await take_over(rig.harness, "new")
    with pytest.raises(LeaseLostError):
        await rig.handler(context_of(stale, "old"))
    assert rig.sender.sent == []
    result = await rig.handler(as_worker(context_of(fresh, "new"), "new"))
    assert result is not None
    assert result.summary == {"outcome": "sent"}
    assert len(rig.sender.sent) == 1
