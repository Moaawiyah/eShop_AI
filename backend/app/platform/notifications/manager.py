"""Notification manager (FR-PLAT-012): channel-independent `notify`.

`notify` writes one row per channel in the caller's transaction and never commits, so a
notification is created atomically with the business change that causes it. In-app rows are
delivered at once. Email rows are queued as `send_notification` jobs (ADR-0016) and sent by the
worker; with email disabled they are recorded as `skipped`. One-time secrets passed as
`secrets` are sealed and never stored in clear or placed in a job payload.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Collection
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.platform.jobs import JobQueue
from app.platform.notifications.models import NotificationRow
from app.platform.notifications.port import Sealer
from app.platform.notifications.templates import render

JOB_SEND_NOTIFICATION = "send_notification"


class Channel(StrEnum):
    IN_APP = "in_app"
    EMAIL = "email"


class NotificationManager:
    def __init__(
        self,
        queue: JobQueue,
        sealer: Sealer,
        *,
        email_enabled: bool,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._queue = queue
        self._sealer = sealer
        self._email_enabled = email_enabled
        self._clock = clock

    async def notify(
        self,
        session: AsyncSession,
        *,
        user_id: int,
        template: str,
        data: dict[str, Any],
        channels: Collection[Channel],
        recipient_email: str | None = None,
        secrets: dict[str, str] | None = None,
        idempotency_key: str | None = None,
    ) -> list[int]:
        """Create the notifications; returns the IDs of the rows created now (a repeated
        `idempotency_key` creates nothing). Secrets are only allowed for the email channel."""
        title, body = render(template, {**data, **dict.fromkeys(secrets or {}, "")})
        created: list[int] = []
        for channel in sorted(channels):
            key = f"{idempotency_key}:{channel}" if idempotency_key else None
            if channel is Channel.IN_APP:
                if secrets:
                    raise ValueError("secrets cannot go to the in-app channel")
                values = {"title": title, "body": body, "status": "delivered"}
                row_id = await self._insert(session, user_id, template, data, channel, key, values)
            else:
                row_id = await self._email(
                    session, user_id, template, data, key, recipient_email, secrets, title
                )
            if row_id is not None:
                created.append(row_id)
        return created

    async def _email(
        self,
        session: AsyncSession,
        user_id: int,
        template: str,
        data: dict[str, Any],
        key: str | None,
        recipient: str | None,
        secrets: dict[str, str] | None,
        title: str,
    ) -> int | None:
        if not self._email_enabled or not recipient:
            skipped: dict[str, Any] = {"title": title, "status": "skipped"}
            return await self._insert(session, user_id, template, data, Channel.EMAIL, key, skipped)
        sealed = self._sealer.seal(json.dumps(secrets)) if secrets else None
        values: dict[str, Any] = {
            "title": title,
            "status": "pending",
            "sealed_data": sealed,
            "recipient": recipient,
        }
        row_id = await self._insert(session, user_id, template, data, Channel.EMAIL, key, values)
        if row_id is not None:
            await self._queue.enqueue(
                session,
                JOB_SEND_NOTIFICATION,
                {"notification_id": row_id},
                idempotency_key=f"notification:{row_id}",
            )
        return row_id

    async def _insert(
        self,
        session: AsyncSession,
        user_id: int,
        template: str,
        data: dict[str, Any],
        channel: Channel,
        key: str | None,
        values: dict[str, Any],
    ) -> int | None:
        statement = (
            insert(NotificationRow)
            .values(
                user_id=user_id,
                channel=str(channel),
                template=template,
                data=data,
                idempotency_key=key,
                created_at=self._clock(),
                **values,
            )
            .on_conflict_do_nothing(
                index_elements=[NotificationRow.idempotency_key],
                index_where=NotificationRow.idempotency_key.is_not(None),
            )
            .returning(NotificationRow.id)
        )
        return (await session.execute(statement)).scalar_one_or_none()
