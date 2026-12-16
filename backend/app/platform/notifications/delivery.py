"""`send_notification` job handler: delivers one queued email (ADR-0016, ADR-0019).

Idempotent: a row that is no longer `pending` is left alone, so a repeated or retried job never
sends twice (a crash between the SMTP reply and the status update can still repeat one message:
delivery is at least once). Sealed data is deleted when the message is sent, rejected or too
old. Errors are redacted by the runner; this module never logs addresses or message text.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.platform.jobs import (
    JobContext,
    JobHandler,
    JobResult,
    PermanentJobError,
    TransientJobError,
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


async def _settle(
    sessions: async_sessionmaker[AsyncSession],
    notification_id: int,
    status: str,
    *,
    error: str | None = None,
    sent_at: datetime | None = None,
    keep_sealed: bool = False,
) -> None:
    async with sessions() as session, session.begin():
        row = await session.get(NotificationRow, notification_id, with_for_update=True)
        if row is None:
            return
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
    async def handle(context: JobContext) -> JobResult | None:
        notification_id = int(context.payload["notification_id"])
        async with sessions() as session:
            row = await session.get(NotificationRow, notification_id)
            if row is None or row.status != "pending" or row.recipient is None:
                return JobResult(summary={"outcome": "nothing_to_send"})
            expired = clock() - row.created_at > max_age
            recipient, template, data = row.recipient, row.template, dict(row.data)
            sealed = row.sealed_data
        if expired:
            await _settle(sessions, notification_id, "failed", error="expired")
            return JobResult(summary={"outcome": "expired"})
        try:
            secrets = json.loads(sealer.unseal(sealed)) if sealed else {}
            title, body = render(template, {**data, **secrets})
            await sender.send(EmailMessage(recipient, title, body))
        except TransientEmailError as error:
            await _settle(sessions, notification_id, "pending", error="transient", keep_sealed=True)
            raise TransientJobError("email delivery failed, will retry") from error
        except (PermanentEmailError, KeyError, ValueError) as error:
            await _settle(sessions, notification_id, "failed", error="permanent")
            raise PermanentJobError("email could not be delivered") from error
        await _settle(sessions, notification_id, "sent", sent_at=clock())
        return JobResult(summary={"outcome": "sent"})

    return handle
