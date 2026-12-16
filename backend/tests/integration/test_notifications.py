"""Notification manager, `send_notification` job and in-app inbox (FR-PLAT-012, SHOP-057)."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from datetime import timedelta

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import Engine, text

from app.core.settings import Settings
from app.database.engine import Database
from app.integrations.mail.memory import MemoryEmailSender
from app.integrations.mail.port import PermanentEmailError, TransientEmailError
from app.platform.jobs import JobContext, JobStatus
from app.platform.notifications import (
    JOB_SEND_NOTIFICATION,
    Channel,
    FernetSealer,
    NotificationManager,
    SealingNotConfiguredError,
    send_notification_handler,
)
from tests.integration.admin_support import count
from tests.integration.auth_support import register, running_app, sign_in
from tests.integration.jobs_support import POLICY, FakeClock, Harness, insert_user
from tests.integration.reset_support import reset_settings

pytestmark = pytest.mark.anyio
KEY = Fernet.generate_key().decode()


@pytest.fixture
async def database(clean_tables: Engine, database_settings: Settings) -> AsyncIterator[Database]:
    database = Database(database_settings)
    try:
        yield database
    finally:
        await database.dispose()


class Rig:
    def __init__(self, database: Database, *, email_enabled: bool = True) -> None:
        self.clock = FakeClock()
        self.harness = Harness(database, self.clock)
        self.sealer = FernetSealer([KEY])
        self.manager = NotificationManager(
            self.harness.queue, self.sealer, email_enabled=email_enabled, clock=self.clock
        )
        self.sender = MemoryEmailSender()
        self.harness.handle(
            JOB_SEND_NOTIFICATION,
            send_notification_handler(
                database.sessions,
                self.sender,
                self.sealer,
                max_age=timedelta(hours=1),
                clock=self.clock,
            ),
        )

    async def notify(self, user_id: int, **kwargs: object) -> list[int]:
        values: dict[str, object] = {
            "user_id": user_id,
            "template": "password_changed",
            "data": {"name": "Ops"},
            "channels": [Channel.IN_APP, Channel.EMAIL],
            "recipient_email": "ops@example.test",
        }
        async with self.harness.sessions() as session:
            created = await self.manager.notify(session, **{**values, **kwargs})  # type: ignore[arg-type]
            await session.commit()
        return created


def rows(
    engine: Engine, sql: str = "SELECT channel, status, attempts FROM notifications ORDER BY id"
):  # type: ignore[no-untyped-def]
    with engine.connect() as conn:
        return [tuple(r) for r in conn.execute(text(sql))]


async def test_notify_creates_one_row_per_channel_and_queues_the_email(
    database: Database, clean_tables: Engine
) -> None:
    rig = Rig(database)
    async with rig.harness.sessions() as session:
        user_id = await insert_user(session)
    assert len(await rig.notify(user_id)) == 2
    assert rows(clean_tables) == [("email", "pending", 0), ("in_app", "delivered", 0)] or rows(
        clean_tables
    ) == [("in_app", "delivered", 0), ("email", "pending", 0)]
    assert (
        count(clean_tables, "SELECT count(*) FROM jobs WHERE job_type = 'send_notification'") == 1
    )
    assert count(clean_tables, "SELECT count(*) FROM jobs WHERE payload::text LIKE '%Ops%'") == 0


async def test_the_worker_sends_the_email_once_and_marks_it_sent(
    database: Database, clean_tables: Engine
) -> None:
    rig = Rig(database)
    async with rig.harness.sessions() as session:
        user_id = await insert_user(session)
    await rig.notify(user_id)
    worker = rig.harness.worker()
    assert await worker.run_once() is True
    assert [m.to for m in rig.sender.sent] == ["ops@example.test"]
    assert "Hello Ops" in rig.sender.sent[0].body
    assert rows(clean_tables, "SELECT status FROM notifications WHERE channel = 'email'") == [
        ("sent",)
    ]
    assert await worker.run_once() is False  # nothing left: no second email
    assert len(rig.sender.sent) == 1


async def test_the_same_job_run_twice_does_not_send_twice(
    database: Database, clean_tables: Engine
) -> None:
    rig = Rig(database)
    async with rig.harness.sessions() as session:
        user_id = await insert_user(session)
    (notification_id, *_) = await rig.notify(user_id, channels=[Channel.EMAIL])
    handler = rig.harness.registry.get(JOB_SEND_NOTIFICATION)
    assert handler is not None
    context = JobContext(1, JOB_SEND_NOTIFICATION, {"notification_id": notification_id}, 1, "c")
    first, second = await handler(context), await handler(context)
    assert first is not None
    assert second is not None
    assert (first.summary["outcome"], second.summary["outcome"]) == ("sent", "nothing_to_send")
    assert len(rig.sender.sent) == 1


async def test_a_repeated_idempotency_key_creates_nothing_new(
    database: Database, clean_tables: Engine
) -> None:
    rig = Rig(database)
    async with rig.harness.sessions() as session:
        user_id = await insert_user(session)
    assert len(await rig.notify(user_id, idempotency_key="evt-1")) == 2
    assert await rig.notify(user_id, idempotency_key="evt-1") == []
    assert count(clean_tables, "SELECT count(*) FROM notifications") == 2
    assert count(clean_tables, "SELECT count(*) FROM jobs") == 1


async def test_transient_failures_are_retried_with_backoff_then_succeed(
    database: Database, clean_tables: Engine
) -> None:
    rig = Rig(database)
    rig.sender.fail_with = [TransientEmailError("down"), TransientEmailError("down")]
    async with rig.harness.sessions() as session:
        user_id = await insert_user(session)
    await rig.notify(user_id, channels=[Channel.EMAIL], secrets={"extra": "s3cret"})
    worker = rig.harness.worker()
    sql = "SELECT status, attempts, (sealed_data IS NOT NULL) FROM notifications"
    await worker.run_once()  # attempt 1 fails
    assert rows(clean_tables, sql) == [("pending", 1, True)]  # sealed data kept for the retry
    assert await worker.run_once() is False  # backoff: not due yet
    rig.clock.advance(seconds=200)
    await worker.run_once()  # attempt 2 fails
    rig.clock.advance(seconds=200)
    await worker.run_once()  # attempt 3 succeeds
    assert rows(clean_tables, sql) == [("sent", 3, False)]
    assert len(rig.sender.sent) == 1


async def test_exhausted_retries_dead_letter_the_job(
    database: Database, clean_tables: Engine
) -> None:
    rig = Rig(database)
    rig.sender.fail_with = [TransientEmailError("down")] * POLICY.max_attempts
    async with rig.harness.sessions() as session:
        user_id = await insert_user(session)
    await rig.notify(user_id, channels=[Channel.EMAIL])
    worker = rig.harness.worker()
    for _ in range(POLICY.max_attempts):
        await worker.run_once()
        rig.clock.advance(seconds=200)
    with clean_tables.connect() as conn:
        job = conn.execute(text("SELECT status, dead_lettered_at FROM jobs")).one()
    assert job[0] == JobStatus.FAILED
    assert job[1] is not None
    assert rig.sender.sent == []


async def test_a_permanent_failure_fails_at_once_and_drops_the_sealed_data(
    database: Database, clean_tables: Engine
) -> None:
    rig = Rig(database)
    rig.sender.fail_with = [PermanentEmailError("rejected")]
    async with rig.harness.sessions() as session:
        user_id = await insert_user(session)
    await rig.notify(user_id, channels=[Channel.EMAIL], secrets={"extra": "s3cret"})
    await rig.harness.worker().run_once()
    assert rows(
        clean_tables, "SELECT status, attempts, (sealed_data IS NULL) FROM notifications"
    ) == [("failed", 1, True)]
    with clean_tables.connect() as conn:
        assert conn.execute(text("SELECT dead_lettered_at IS NOT NULL FROM jobs")).scalar_one()


async def test_an_old_notification_is_not_sent_and_its_secret_is_dropped(
    database: Database, clean_tables: Engine
) -> None:
    rig = Rig(database)
    async with rig.harness.sessions() as session:
        user_id = await insert_user(session)
    await rig.notify(user_id, channels=[Channel.EMAIL], secrets={"extra": "s3cret"})
    rig.clock.advance(hours=2)
    await rig.harness.worker().run_once()
    assert rig.sender.sent == []
    assert rows(
        clean_tables, "SELECT status, last_error, (sealed_data IS NULL) FROM notifications"
    ) == [("failed", "expired", True)]


async def test_secrets_are_sealed_and_never_in_the_job_payload(
    database: Database, clean_tables: Engine
) -> None:
    rig = Rig(database)
    async with rig.harness.sessions() as session:
        user_id = await insert_user(session)
    await rig.notify(user_id, channels=[Channel.EMAIL], secrets={"link": "https://x/#token=SEKRIT"})
    for table in ("notifications", "jobs", "job_attempts"):
        with clean_tables.connect() as conn:
            dump = "\n".join(conn.execute(text(f"SELECT t::text FROM {table} t")).scalars())  # noqa: S608
        assert "SEKRIT" not in dump, table
    with clean_tables.connect() as conn:
        sealed = conn.execute(text("SELECT sealed_data FROM notifications")).scalar_one()
    assert json.loads(rig.sealer.unseal(sealed)) == {"link": "https://x/#token=SEKRIT"}


async def test_with_email_disabled_the_row_is_skipped_and_no_job_is_queued(
    database: Database, clean_tables: Engine
) -> None:
    rig = Rig(database, email_enabled=False)
    async with rig.harness.sessions() as session:
        user_id = await insert_user(session)
    await rig.notify(user_id)
    assert sorted(rows(clean_tables)) == [("email", "skipped", 0), ("in_app", "delivered", 0)]
    assert count(clean_tables, "SELECT count(*) FROM jobs") == 0


async def test_secrets_are_refused_for_in_app_and_without_a_key(
    database: Database, clean_tables: Engine
) -> None:
    rig = Rig(database)
    async with rig.harness.sessions() as session:
        user_id = await insert_user(session)
    with pytest.raises(ValueError, match="in-app"):
        await rig.notify(user_id, secrets={"x": "y"})
    keyless = NotificationManager(
        rig.harness.queue, FernetSealer([]), email_enabled=True, clock=rig.clock
    )
    async with rig.harness.sessions() as session:
        with pytest.raises(SealingNotConfiguredError):
            await keyless.notify(
                session,
                user_id=user_id,
                template="password_changed",
                data={"name": "Ops"},
                channels=[Channel.EMAIL],
                recipient_email="ops@example.test",
                secrets={"x": "y"},
            )


async def test_the_inbox_is_private_ordered_and_markable(
    database_settings: Settings, clean_tables: Engine
) -> None:
    settings = reset_settings(database_settings)
    async with (
        running_app(settings) as (app, ada),
        running_app(settings) as (_, bob),
    ):
        await register(ada, "ada@example.com")
        await register(bob, "bob@example.com")
        await sign_in(ada, "ada@example.com")
        await sign_in(bob, "bob@example.com")
        ids = {}
        for who, email in (("ada", "ada@example.com"), ("bob", "bob@example.com")):
            user_id = count(clean_tables, "SELECT id FROM users WHERE email = :e", e=email)
            async with app.state.database.session() as session:
                created = await app.state.notifications.notify(
                    session,
                    user_id=user_id,
                    template="password_changed",
                    data={"name": who},
                    channels=[Channel.IN_APP],
                )
                await session.commit()
            ids[who] = created[0]
        inbox = (await ada.get("/api/v1/me/notifications")).json()
        assert [i["id"] for i in inbox["items"]] == [ids["ada"]]
        assert inbox["unread_count"] == 1
        # Bob cannot read or mark Ada's notification: 404, and it stays unread.
        stolen = await bob.post(f"/api/v1/me/notifications/{ids['ada']}/read")
        assert (stolen.status_code, stolen.json()["code"]) == (404, "notification_not_found")
        assert (await ada.get("/api/v1/me/notifications")).json()["unread_count"] == 1
        assert (await ada.post(f"/api/v1/me/notifications/{ids['ada']}/read")).status_code == 204
        assert (await ada.post(f"/api/v1/me/notifications/{ids['ada']}/read")).status_code == 204
        after = (await ada.get("/api/v1/me/notifications?unread_only=true")).json()
        assert (after["items"], after["unread_count"]) == ([], 0)
        assert (await ada.get("/api/v1/me/notifications?limit=0")).status_code == 422
        assert (await ada.post("/api/v1/me/notifications/0/read")).status_code == 422


async def test_the_inbox_requires_a_signed_in_user(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with running_app(reset_settings(database_settings)) as (_, guest):
        assert (await guest.get("/api/v1/me/notifications")).status_code == 401
        assert (await guest.post("/api/v1/me/notifications/1/read")).status_code == 401
