"""In-app notification inbox of one user (object-level: every query filters by user)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.platform.notifications.models import NotificationRow

MAX_LIMIT = 100
IN_APP = "in_app"


@dataclass(frozen=True, slots=True)
class InAppNotification:
    id: int
    title: str
    body: str
    created_at: datetime
    read: bool


@dataclass(frozen=True, slots=True)
class Inbox:
    items: list[InAppNotification]
    unread_count: int


async def list_inbox(
    session: AsyncSession, user_id: int, *, limit: int = 20, unread_only: bool = False
) -> Inbox:
    """Newest first; `unread_count` counts all unread notifications, not just this page."""
    mine = (NotificationRow.user_id == user_id) & (NotificationRow.channel == IN_APP)
    query = select(NotificationRow).where(mine)
    if unread_only:
        query = query.where(NotificationRow.read_at.is_(None))
    rows = await session.scalars(
        query.order_by(NotificationRow.created_at.desc(), NotificationRow.id.desc()).limit(
            min(max(limit, 1), MAX_LIMIT)
        )
    )
    unread = await session.scalar(
        select(func.count())
        .select_from(NotificationRow)
        .where(mine, NotificationRow.read_at.is_(None))
    )
    items = [
        InAppNotification(r.id, r.title or "", r.body or "", r.created_at, r.read_at is not None)
        for r in rows
    ]
    return Inbox(items, unread or 0)


async def mark_read(
    session: AsyncSession, user_id: int, notification_id: int, now: datetime
) -> bool:
    """Mark one of the user's notifications read; False when it is not theirs or unknown."""
    result = await session.execute(
        update(NotificationRow)
        .where(
            NotificationRow.id == notification_id,
            NotificationRow.user_id == user_id,
            NotificationRow.channel == IN_APP,
        )
        .values(read_at=func.coalesce(NotificationRow.read_at, now))
        .returning(NotificationRow.id)
    )
    return result.scalar_one_or_none() is not None
