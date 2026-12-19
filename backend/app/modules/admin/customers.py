"""Customer administration use cases (SHOP-044, FR-ADM-009); the transaction boundary is here.

Disabling or enabling locks the user row, writes the change and ONE audit entry in a single
transaction. That commit ends the account's access: every request re-reads the account state and
the credential version (advanced by every change). Deleting the user's Redis sessions afterwards is
cleanup and may fail without weakening the change. Refusals and no-ops (already in that state)
record nothing. Back-office accounts can be targeted too, but only by an actor holding
`roles.manage`, and the last active administrator can never be disabled.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Sequence
from math import ceil

from redis.exceptions import RedisError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import Permission, Role
from app.core.security_events import security_event
from app.modules.admin.audit_actions import AuditAction
from app.modules.admin.customer_schemas import (
    CustomerAddressResponse,
    CustomerDetailResponse,
    CustomerListResponse,
    CustomerSummaryResponse,
)
from app.modules.admin.errors import (
    CannotDisableSelfError,
    CustomerNotFoundError,
    LastAdministratorError,
)
from app.modules.admin.schemas import AdminPagination
from app.modules.auth.authorization import Actor
from app.modules.auth.errors import PermissionDeniedError
from app.modules.auth.sessions import SessionStore
from app.modules.orders.admin_service import OrdersAdminService
from app.modules.users import (
    AddressBook,
    CustomerDirectory,
    CustomerSummary,
    UsersService,
    normalize_email,
)
from app.platform import audit

# Below the frontend proxy timeout (10 s), so a hanging Redis does not turn into a 502.
SESSION_CLEANUP_SECONDS = 3.0


class CustomerAdministration:
    def __init__(self, session: AsyncSession, sessions: SessionStore) -> None:
        self._session = session
        self._sessions = sessions
        self._customers = CustomerDirectory(session)
        self._users = UsersService(session)

    async def search(self, email: str | None, page: int, page_size: int) -> CustomerListResponse:
        """Customers (no back-office role), newest first, MASKED; `email` is an exact match."""
        normalized: str | None = None
        if email is not None:
            try:
                normalized = normalize_email(email)
            except ValueError:
                return _page([], 0, page, page_size)  # cannot be registered, cannot match
        rows, total = await self._customers.page(normalized, page_size, (page - 1) * page_size)
        return _page(rows, total, page, page_size)

    async def detail(self, user_id: int) -> CustomerDetailResponse:
        record = await self._customers.get(user_id)
        if record is None:
            raise CustomerNotFoundError
        stats = await OrdersAdminService(self._session).customer_stats([user_id])
        count, spent = stats.get(user_id, (0, 0))
        addresses = await AddressBook(self._session).for_user(user_id)
        return CustomerDetailResponse(
            id=record.id,
            email=record.email,
            display_name=record.display_name,
            is_active=record.is_active,
            is_staff=record.is_staff,
            created_at=record.created_at,
            order_count=count,
            total_spent_cents=spent,
            addresses=[
                CustomerAddressResponse(
                    id=a.id,
                    city=a.address.city,
                    region=a.address.region,
                    postal_code=a.address.postal_code,
                    country_code=a.address.country_code,
                    is_default=a.is_default,
                )
                for a in addresses
            ],
        )

    async def disable(self, actor: Actor, user_id: int) -> CustomerDetailResponse:
        if user_id == actor.user_id:
            security_event("customer_change_refused", actor_id=actor.user_id, reason="self")
            raise CannotDisableSelfError
        await self._set_active(actor, user_id, active=False)
        # The commit above already ended the account's access: every request re-reads the account
        # state and credential version. Deleting the Redis records is cleanup, so an outage here
        # must not report a failure, or keep the administrator waiting, for a change that is in
        # force (SECURITY 5.2).
        try:
            async with asyncio.timeout(SESSION_CLEANUP_SECONDS):  # TimeoutError is an OSError
                await self._sessions.revoke_user(user_id)
        except (RedisError, OSError):
            security_event("sessions_revoke_deferred", actor_id=actor.user_id, user_id=user_id)
        return await self.detail(user_id)

    async def enable(self, actor: Actor, user_id: int) -> CustomerDetailResponse:
        await self._set_active(actor, user_id, active=True)
        return await self.detail(user_id)

    async def _set_active(self, actor: Actor, user_id: int, *, active: bool) -> None:
        if await self._customers.get(user_id) is None:
            raise CustomerNotFoundError
        roles = await self._users.roles.roles_of(user_id)
        if roles and Permission.ROLES_MANAGE not in actor.permissions:
            security_event("customer_change_refused", actor_id=actor.user_id, reason="staff")
            raise PermissionDeniedError
        if not active and Role.ADMINISTRATOR in roles:
            await self._users.roles.lock_administrators()  # serializes concurrent disables
            if (
                await self._users.roles.count_active_holders(Role.ADMINISTRATOR, excluding=user_id)
                == 0
            ):
                await self._session.rollback()
                security_event(
                    "customer_change_refused", actor_id=actor.user_id, reason="last_admin"
                )
                raise LastAdministratorError
        current = await self._customers.get(user_id, lock=True)  # row lock: a stable before-state
        if current is None:
            raise CustomerNotFoundError
        if current.is_active is active:
            await self._session.rollback()  # idempotent: nothing changed, nothing audited
            return
        await self._customers.set_active(user_id, active)
        action = AuditAction.CUSTOMER_ENABLE if active else AuditAction.CUSTOMER_DISABLE
        await audit.record(
            self._session,
            audit.AuditActor.user(actor.user_id),
            action,
            "user",
            user_id,
            {"is_active": {"before": current.is_active, "after": active}},
        )
        await self._session.commit()
        security_event(
            "customer_enabled" if active else "customer_disabled",
            level=logging.INFO,
            actor_id=actor.user_id,
            user_id=user_id,
        )


def _page(
    rows: Sequence[CustomerSummary], total: int, page: int, page_size: int
) -> CustomerListResponse:
    return CustomerListResponse(
        items=[
            CustomerSummaryResponse(
                id=r.id,
                masked_email=r.masked_email,
                masked_name=r.masked_name,
                is_active=r.is_active,
                created_at=r.created_at,
            )
            for r in rows
        ],
        pagination=AdminPagination(
            page=page, page_size=page_size, total_items=total, total_pages=ceil(total / page_size)
        ),
    )
