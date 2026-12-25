"""Append-only audit service (SHOP-041, FR-PLAT-011, FR-ADM-010/011, ARCHITECTURE 3.7).

`record` writes in the CALLER's transaction and never commits, so a business change and its
audit entry commit or roll back together. The correlation ID comes from the request context.
Failed or refused writes record no write entry; selected security events are entries of their
own (`security_rules`).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import get_request_id
from app.platform.audit.models import AuditEventRow
from app.platform.audit.redaction import ChangeSet, redact_changes

MAX_TEXT = 200


@dataclass(frozen=True, slots=True)
class AuditActor:
    """Who acted: a user (`user_id` set) or the system (`user_id` None, e.g. `system:cli`)."""

    user_id: int | None
    label: str

    @classmethod
    def user(cls, user_id: int) -> AuditActor:
        return cls(user_id, f"user:{user_id}")

    @classmethod
    def system(cls, label: str) -> AuditActor:
        return cls(None, label if label.startswith("system:") else f"system:{label}")


@dataclass(frozen=True, slots=True)
class AuditEvent:
    id: int
    actor_id: int | None
    actor_label: str
    action: str
    target_type: str
    target_id: str
    changes: dict[str, Any]
    correlation_id: str | None
    occurred_at: datetime


@dataclass(frozen=True, slots=True)
class AuditFilters:
    actor_id: int | None = None
    action: str | None = None
    target_type: str | None = None
    target_id: str | None = None
    occurred_from: datetime | None = None  # inclusive
    occurred_to: datetime | None = None  # exclusive
    exclude_actions: tuple[str, ...] = ()

    def conditions(self) -> list[ColumnElement[bool]]:
        row = AuditEventRow
        found: list[ColumnElement[bool]] = []
        if self.actor_id is not None:
            found.append(row.actor_id == self.actor_id)
        if self.action is not None:
            found.append(row.action == self.action)
        if self.target_type is not None:
            found.append(row.target_type == self.target_type)
        if self.target_id is not None:
            found.append(row.target_id == self.target_id)
        if self.occurred_from is not None:
            found.append(row.occurred_at >= self.occurred_from)
        if self.occurred_to is not None:
            found.append(row.occurred_at < self.occurred_to)
        if self.exclude_actions:
            found.append(row.action.not_in(self.exclude_actions))
        return found


def _event(row: AuditEventRow) -> AuditEvent:
    return AuditEvent(
        id=row.id,
        actor_id=row.actor_id,
        actor_label=row.actor_label,
        action=row.action,
        target_type=row.target_type,
        target_id=row.target_id,
        changes=row.changes,
        correlation_id=row.correlation_id,
        occurred_at=row.occurred_at,
    )


async def record(
    session: AsyncSession,
    actor: AuditActor,
    action: str,
    target_type: str,
    target_id: int | str,
    changes: ChangeSet | None = None,
) -> AuditEvent:
    """Add one audit entry to the caller's transaction (flushed, not committed)."""
    row = AuditEventRow(
        actor_id=actor.user_id,
        actor_label=actor.label[:MAX_TEXT],
        action=action[:MAX_TEXT],
        target_type=target_type[:MAX_TEXT],
        target_id=str(target_id)[:MAX_TEXT],
        changes=redact_changes(changes),
        correlation_id=get_request_id(),
    )
    session.add(row)
    await session.flush()
    await session.refresh(row)  # server-generated occurred_at
    return _event(row)


async def search(
    session: AsyncSession, filters: AuditFilters, *, limit: int, offset: int
) -> tuple[list[AuditEvent], int]:
    """Entries matching `filters`, newest first (stable order: time, then ID), with the total."""
    conditions = filters.conditions()
    counted = await session.execute(
        select(func.count()).select_from(AuditEventRow).where(*conditions)
    )
    rows = await session.execute(
        select(AuditEventRow)
        .where(*conditions)
        .order_by(AuditEventRow.occurred_at.desc(), AuditEventRow.id.desc())
        .limit(limit)
        .offset(offset)
        .execution_options(populate_existing=True)
    )
    return [_event(row) for row in rows.scalars()], int(counted.scalar_one())
