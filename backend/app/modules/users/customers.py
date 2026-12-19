"""Customer accounts for the back office (SHOP-044): the public users interface.

A customer is a user without a back-office role. Lists expose only MASKED personal fields
(`CustomerSummary`); the full record (`CustomerRecord`) is for the detail view. Writes never
commit: the admin use case owns the transaction so the change and its audit entry are one unit.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import ColumnElement, exists, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.users.masking import mask_email, mask_name
from app.modules.users.models import User
from app.modules.users.role_models import UserRoleRow


@dataclass(frozen=True, slots=True)
class CustomerSummary:
    """List row: no unmasked personal data."""

    id: int
    masked_email: str
    masked_name: str
    is_active: bool
    created_at: datetime


@dataclass(frozen=True, slots=True)
class CustomerRecord:
    id: int
    email: str
    display_name: str
    is_active: bool
    created_at: datetime
    is_staff: bool


def _is_customer() -> ColumnElement[bool]:
    return ~exists().where(UserRoleRow.user_id == User.id)


class CustomerDirectory:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def page(
        self, email: str | None, limit: int, offset: int
    ) -> tuple[list[CustomerSummary], int]:
        """Customer accounts (no back-office role), newest first; `email` is an exact,
        already normalized match on the case-insensitive unique index."""
        conditions = [_is_customer()]
        if email is not None:
            conditions.append(func.lower(User.email) == email.lower())
        total = (
            await self._session.execute(select(func.count()).select_from(User).where(*conditions))
        ).scalar_one()
        rows = (
            await self._session.scalars(
                select(User)
                .where(*conditions)
                .order_by(User.created_at.desc(), User.id.desc())
                .limit(limit)
                .offset(offset)
                .execution_options(populate_existing=True)
            )
        ).all()
        summaries = [
            CustomerSummary(
                u.id, mask_email(u.email), mask_name(u.display_name), u.is_active, u.created_at
            )
            for u in rows
        ]
        return summaries, int(total)

    async def get(self, user_id: int, *, lock: bool = False) -> CustomerRecord | None:
        """Any account by ID (`is_staff` tells back-office users apart); optionally row-locked."""
        query = select(User).where(User.id == user_id).execution_options(populate_existing=True)
        if lock:
            query = query.with_for_update()
        user = (await self._session.scalars(query)).one_or_none()
        if user is None:
            return None
        staff = (
            await self._session.execute(select(exists().where(UserRoleRow.user_id == user_id)))
        ).scalar_one()
        return CustomerRecord(
            user.id, user.email, user.display_name, user.is_active, user.created_at, bool(staff)
        )

    async def set_active(self, user_id: int, active: bool) -> None:
        """Both directions advance `credential_version` in the same statement: disabling, so that
        every session issued before it stays invalid for good; enabling, so that this also holds
        for an account disabled by an older release or directly in the database."""
        values: dict[str, object] = {
            "is_active": active,
            "credential_version": User.credential_version + 1,
            "updated_at": func.now(),
        }
        await self._session.execute(update(User).where(User.id == user_id).values(**values))
