"""Audit search use case (SHOP-041, FR-ADM-011): read-only, no update or delete path exists."""

from __future__ import annotations

from math import ceil

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.admin.schemas import (
    AdminPagination,
    AuditActorResponse,
    AuditEventResponse,
    AuditListResponse,
)
from app.modules.users import UsersService
from app.platform import audit


async def search_audit(
    session: AsyncSession, filters: audit.AuditFilters, page: int, page_size: int
) -> AuditListResponse:
    events, total = await audit.search(
        session, filters, limit=page_size, offset=(page - 1) * page_size
    )
    actor_ids = {event.actor_id for event in events if event.actor_id is not None}
    actors = await UsersService(session).get_many(actor_ids)  # public users interface
    items = []
    for event in events:
        user = actors.get(event.actor_id) if event.actor_id is not None else None
        items.append(
            AuditEventResponse(
                id=event.id,
                occurred_at=event.occurred_at,
                actor=AuditActorResponse(
                    id=user.id, email=user.email, display_name=user.display_name
                )
                if user
                else None,
                actor_label=event.actor_label,
                action=event.action,
                target_type=event.target_type,
                target_id=event.target_id,
                changes=event.changes,
                correlation_id=event.correlation_id,
            )
        )
    pagination = AdminPagination(
        page=page, page_size=page_size, total_items=total, total_pages=ceil(total / page_size)
    )
    return AuditListResponse(items=items, pagination=pagination)
