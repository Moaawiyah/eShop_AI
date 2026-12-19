"""Back-office role assignments (SHOP-040): the public users interface for roles.

Methods never commit: the caller (a use case in the admin or auth module, or the CLI) owns the
transaction, so a role change and its audit entry commit or roll back together (ARCHITECTURE
3.7). A grant or revoke that changes something also advances `credential_version`, so sessions
issued with the former access level are refused from the commit on, whatever Redis does
(SECURITY 5.2). Reads bypass the identity map so they always see rows committed by other
transactions.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import delete, func, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import Role, parse_role
from app.modules.users.models import User
from app.modules.users.role_models import UserRoleRow

# Serializes changes that can remove the last active administrator (any session, any process).
ADMINISTRATOR_LOCK_KEY = 0x45534801


@dataclass(frozen=True, slots=True)
class UserAccess:
    """What authorization needs about a user, read fresh from the database."""

    user_id: int
    is_active: bool
    roles: frozenset[Role]


@dataclass(frozen=True, slots=True)
class StaffMember:
    user_id: int
    email: str
    display_name: str
    is_active: bool
    roles: frozenset[Role]
    created_at: datetime


def _roles(values: Collection[str | None]) -> frozenset[Role]:
    parsed = (parse_role(value) for value in values if value is not None)
    return frozenset(role for role in parsed if role is not None)


class UserRoles:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def access_of(self, user_id: int) -> UserAccess | None:
        """Active flag and roles in one query; None for an unknown user."""
        rows = (
            await self._session.execute(
                select(User.is_active, UserRoleRow.role)
                .outerjoin(UserRoleRow, UserRoleRow.user_id == User.id)
                .where(User.id == user_id)
            )
        ).all()
        if not rows:
            return None
        return UserAccess(user_id, rows[0][0], _roles([row[1] for row in rows]))

    async def roles_of(self, user_id: int) -> frozenset[Role]:
        rows = await self._session.execute(
            select(UserRoleRow.role).where(UserRoleRow.user_id == user_id)
        )
        return _roles(rows.scalars().all())

    async def lock_user(self, user_id: int) -> None:
        """Serialize role changes of one user, so `roles_of` read next stays true until the commit.

        NO KEY: audit entries of other administrators may still reference the user, which a full
        row lock would block (two administrators changing each other would deadlock).
        """
        await self._session.execute(
            select(User.id).where(User.id == user_id).with_for_update(key_share=True)
        )

    async def grant(self, user_id: int, role: Role, granted_by: int | None) -> bool:
        """Grant a role; False when the user already held it (idempotent)."""
        statement = (
            insert(UserRoleRow)
            .values(user_id=user_id, role=role.value, granted_by=granted_by)
            .on_conflict_do_nothing()
            .returning(UserRoleRow.user_id)
        )
        changed = (await self._session.execute(statement)).first() is not None
        if changed:
            await self._end_sessions(user_id)
        return changed

    async def revoke(self, user_id: int, role: Role) -> bool:
        """Revoke a role; False when the user did not hold it."""
        result = await self._session.execute(
            delete(UserRoleRow)
            .where(UserRoleRow.user_id == user_id, UserRoleRow.role == role.value)
            .returning(UserRoleRow.user_id)
        )
        changed = result.first() is not None
        if changed:
            await self._end_sessions(user_id)
        return changed

    async def _end_sessions(self, user_id: int) -> None:
        await self._session.execute(
            update(User)
            .where(User.id == user_id)
            .values(credential_version=User.credential_version + 1)
        )

    async def lock_administrators(self) -> None:
        """Take the transaction-scoped lock that serializes last-administrator checks."""
        await self._session.execute(
            text("SELECT pg_advisory_xact_lock(:key)").bindparams(key=ADMINISTRATOR_LOCK_KEY)
        )

    async def count_active_holders(self, role: Role, *, excluding: int) -> int:
        """Active users holding `role`, not counting user `excluding`."""
        count = await self._session.execute(
            select(func.count())
            .select_from(UserRoleRow)
            .join(User, User.id == UserRoleRow.user_id)
            .where(UserRoleRow.role == role.value, User.is_active, User.id != excluding)
        )
        return int(count.scalar_one())

    async def staff_page(self, limit: int, offset: int) -> tuple[list[StaffMember], int]:
        """Users with at least one role, ordered by ID, with the total count."""
        holders = select(UserRoleRow.user_id).distinct().subquery()
        total = (
            await self._session.execute(select(func.count()).select_from(holders))
        ).scalar_one()
        users = (
            await self._session.execute(
                select(User)
                .where(User.id.in_(select(holders.c.user_id)))
                .order_by(User.id)
                .limit(limit)
                .offset(offset)
                .execution_options(populate_existing=True)
            )
        ).scalars()
        members = list(users)
        by_user: dict[int, list[str]] = {member.id: [] for member in members}
        if by_user:
            rows = await self._session.execute(
                select(UserRoleRow.user_id, UserRoleRow.role).where(
                    UserRoleRow.user_id.in_(by_user)
                )
            )
            for user_id, role in rows:
                by_user[user_id].append(role)
        return (
            [
                StaffMember(
                    m.id, m.email, m.display_name, m.is_active, _roles(by_user[m.id]), m.created_at
                )
                for m in members
            ],
            int(total),
        )
