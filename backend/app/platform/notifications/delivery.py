"""`send_notification` job handler: delivers one queued email (ADR-0016, ADR-0019).

Exactly one delivery per row, at least once per message. The whole delivery runs in ONE
transaction that first verifies the job lease (`hold_lease`) and then locks the notification row
(`FOR UPDATE SKIP LOCKED`): two executions can never send the same row at the same time, a
stale execution whose lease was reclaimed cannot send or commit, and the `sent` status commits
together with the row's cleared secrets. A row that is no longer `pending` is left alone, so a
repeated or retried job never sends twice after a recorded success. The residual window is the
one inherent to SMTP: if the process dies after the server accepted the message but before the
commit, the row is still `pending` and the reclaimed job sends the message once more. Sealed data
is deleted when the message is sent, rejected or too old. Errors are redacted by the runner; this
module never logs addresses or message text.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.platform.jobs import (
    JobContext,
    JobError,
    JobHandler,
    JobResult,
    PermanentJobError,
    TransientJobError,
    hold_lease,
)
from app.platform.notifications.models import NotificationRow
from app.platform.notifications.port import (
    EmailMessage,
    EmailSender,
    PermanentEmailError,
    Sealer,
    TransientEmailError,
)
from app.platform.notifications.templates import render

logger = logging.getLogger(__name__)
MAX_ERROR_LENGTH = 200


def _settle(
    row: NotificationRow,
    status: str,
    *,
    error: str | None = None,
    sent_at: datetime | None = None,
    keep_sealed: bool = False,
) -> None:
    row.status = status
    row.attempts += 1
    row.last_error = error
    row.sent_at = sent_at
    if not keep_sealed:
        row.sealed_data = None


def send_notification_handler(
    sessions: async_sessionmaker[AsyncSession],
    sender: EmailSender,
    sealer: Sealer,
    *,
    max_age: timedelta,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> JobHandler:
    async def deliver(row: NotificationRow) -> JobResult | JobError:
        """Send one locked pending row and settle it; a returned error is raised by the caller
        after the transaction commits (raising inside would roll the settlement back)."""
        if clock() - row.created_at > max_age:
            _settle(row, "failed", error="expired")
            return JobResult(summary={"outcome": "expired"})
        try:
            secrets = json.loads(sealer.unseal(row.sealed_data)) if row.sealed_data else {}
            title, body = render(row.template, {**row.data, **secrets})
            assert row.recipient is not None  # noqa: S101  (checked by the caller)
            await sender.send(EmailMessage(row.recipient, title, body))
        except TransientEmailError as error:
            _settle(row, "pending", error="transient", keep_sealed=True)
            failure = TransientJobError("email delivery failed, will retry")
            failure.__cause__ = error
            return failure
        except (PermanentEmailError, KeyError, ValueError) as error:
            _settle(row, "failed", error="permanent")
            permanent = PermanentJobError("email could not be delivered")
            permanent.__cause__ = error
            return permanent
        _settle(row, "sent", sent_at=clock())
        return JobResult(summary={"outcome": "sent"})

    async def handle(context: JobContext) -> JobResult | None:
        notification_id = int(context.payload["notification_id"])
        async with sessions() as session, session.begin():
            await hold_lease(session, context)
            row = await session.scalar(
                select(NotificationRow)
                .where(NotificationRow.id == notification_id)
                .with_for_update(skip_locked=True)
            )
            if row is None:
                if await session.scalar(
                    select(NotificationRow.id).where(NotificationRow.id == notification_id)
                ):  # exists but is locked: another execution is delivering it right now
                    raise TransientJobError("the notification is being delivered elsewhere")
                return JobResult(summary={"outcome": "nothing_to_send"})
            if row.status != "pending" or row.recipient is None:
                return JobResult(summary={"outcome": "nothing_to_send"})
            outcome = await deliver(row)
        if isinstance(outcome, JobError):
            raise outcome
        return outcome

    return handle
