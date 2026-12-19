"""Role management use cases (SHOP-040, FR-ADM-002); the transaction boundary is here.

A grant or revoke writes the role change, the target's next credential version and the audit
entry in ONE transaction. That commit ends every session of the target, so the new access level
applies at once; deleting the Redis records afterwards is cleanup and may fail without changing
the answer. Refusals and no-ops record no audit entry and end no session.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import Role
from app.core.security_events import security_event
from app.modules.admin.audit_actions import AuditAction
from app.modules.admin.errors import LastAdministratorError, TargetNotFoundError
from app.modules.admin.session_cleanup import delete_ended_sessions
from app.modules.auth.authorization import Actor
from app.modules.auth.sessions import SessionStore
from app.modules.users import StaffMember, UserAccount, UsersService
from app.platform import audit


@dataclass(frozen=True, slots=True)
class UserWithRoles:
    user_id: int
    email: str
    display_name: str
    is_active: bool
    roles: frozenset[Role]


@dataclass(frozen=True, slots=True)
class StaffPage:
    items: list[StaffMember]
    page: int
    page_size: int
    total: int


def _with_roles(user: UserAccount, roles: frozenset[Role]) -> UserWithRoles:
    return UserWithRoles(user.id, user.email, user.display_name, user.is_active, roles)


class RoleAdministration:
    def __init__(self, session: AsyncSession, sessions: SessionStore) -> None:
        self._session = session
        self._sessions = sessions
        self._users = UsersService(session)

    async def staff(self, page: int, page_size: int) -> StaffPage:
        members, total = await self._users.roles.staff_page(page_size, (page - 1) * page_size)
        return StaffPage(members, page, page_size, total)

    async def find_by_email(self, email: str) -> UserWithRoles:
        user = await self._users.get_by_email(email)
        if user is None:
            raise TargetNotFoundError
        return _with_roles(user, await self._users.roles.roles_of(user.id))

    async def grant(self, actor: Actor, user_id: int, role: Role) -> UserWithRoles:
        """Grant `role` (idempotent: an already held role changes and records nothing)."""
        user = await self._users.get_by_id(user_id)
        if user is None:
            raise TargetNotFoundError
        await self._users.roles.lock_user(user_id)  # `before` is now the state being changed
        before = await self._users.roles.roles_of(user_id)
        if not await self._users.roles.grant(user_id, role, actor.user_id):
            return _with_roles(user, before)
        after = before | {role}
        await self._record(actor, AuditAction.ROLE_GRANT, user_id, before, after)
        await self._session.commit()
        await delete_ended_sessions(self._sessions, actor_id=actor.user_id, user_id=user_id)
        security_event(
            "role_granted",
            level=logging.INFO,
            actor_id=actor.user_id,
            user_id=user_id,
            role=role.value,
        )
        return _with_roles(user, after)

    async def revoke(self, actor: Actor, user_id: int, role: Role) -> UserWithRoles:
        """Revoke `role`, never leaving the system without an active administrator."""
        user = await self._users.get_by_id(user_id)
        if user is None:
            raise TargetNotFoundError
        if role is Role.ADMINISTRATOR:
            await self._users.roles.lock_administrators()  # serializes concurrent revokes
        await self._users.roles.lock_user(user_id)
        before = await self._users.roles.roles_of(user_id)
        if not await self._users.roles.revoke(user_id, role):
            await self._session.rollback()
            return _with_roles(user, before)
        remaining = await self._users.roles.count_active_holders(role, excluding=user_id)
        if role is Role.ADMINISTRATOR and remaining == 0:
            await self._session.rollback()
            security_event(
                "role_change_refused", actor_id=actor.user_id, user_id=user_id, reason="last_admin"
            )
            raise LastAdministratorError
        after = before - {role}
        await self._record(actor, AuditAction.ROLE_REVOKE, user_id, before, after)
        await self._session.commit()
        await delete_ended_sessions(self._sessions, actor_id=actor.user_id, user_id=user_id)
        security_event(
            "role_revoked",
            level=logging.INFO,
            actor_id=actor.user_id,
            user_id=user_id,
            role=role.value,
        )
        return _with_roles(user, after)

    async def _record(
        self,
        actor: Actor,
        action: AuditAction,
        user_id: int,
        before: frozenset[Role],
        after: frozenset[Role],
    ) -> None:
        changes = {"roles": {"before": sorted(before), "after": sorted(after)}}
        await audit.record(
            self._session, audit.AuditActor.user(actor.user_id), action, "user", user_id, changes
        )
