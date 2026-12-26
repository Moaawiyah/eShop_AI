"""Central server-side authorization (SHOP-040, FR-ADM-001, NFR-SEC-005).

`require_permission(Permission.X)` is the only way a back-office route authorizes a caller:

* no valid session: 401;
* a signed-in caller without the permission (a customer, or a role that lacks it): 403 and a
  `authorization_denied` security event (never the session token, only the user ID and route);
* otherwise an `Actor` for the handler.

Every call re-reads `is_active` and the roles from PostgreSQL, so disabling an account or
revoking a role takes effect on the very next request, before any session is revoked. The
session must also be a staff session (issued with the stricter timeouts): a session created
before a role was granted is refused until the user signs in again.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

from fastapi import Depends, Request, params

from app.core.permissions import Permission, Role, permissions_for
from app.core.security_events import security_event
from app.database.session import SessionDep
from app.modules.auth.dependencies import Components, CurrentSession
from app.modules.auth.errors import (
    MfaEnrollmentRequiredError,
    NotAuthenticatedError,
    PermissionDeniedError,
)
from app.modules.auth.mfa_repository import MfaRepository
from app.modules.auth.reauth import ensure_recent
from app.modules.users import UsersService


@dataclass(frozen=True, slots=True)
class Actor:
    """The authorized back-office caller of a request."""

    user_id: int
    roles: frozenset[Role]
    permissions: frozenset[Permission]
    session_id_hash: str


class PermissionGuard:
    """Dependency callable for one permission; the route guard test looks for `permission`.

    `alternatives` are further permissions that also admit the caller (for example `audit.read`
    or `audit.read_own`); the handler then narrows what each one may see. `recent_reauth`
    marks a sensitive change that needs a fresh password or MFA-code check.
    """

    def __init__(
        self, permission: Permission, *alternatives: Permission, recent_reauth: bool = False
    ) -> None:
        self.permission = permission
        self.accepted = frozenset({permission, *alternatives})
        self.recent_reauth = recent_reauth

    async def __call__(
        self,
        request: Request,
        record: CurrentSession,
        session: SessionDep,
        components: Components,
    ) -> Actor:
        if record is None or record.user_id is None:
            raise NotAuthenticatedError
        access = await UsersService(session).roles.access_of(record.user_id)
        if access is None or not access.is_active:
            raise NotAuthenticatedError
        granted = permissions_for(access.roles)
        reason = None
        if not record.is_staff:
            reason = "not_staff_session"
        elif not self.accepted & granted:
            reason = "missing_permission"
        if reason is not None:
            route = getattr(request.scope.get("route"), "path", "<unmatched>")
            security_event(
                "authorization_denied",
                user_id=record.user_id,
                permission=self.permission.value,
                route=str(route),
                reason=reason,
                is_staff=record.is_staff,
            )
            raise PermissionDeniedError
        settings = request.app.state.settings
        if settings.admin_mfa_required and not await MfaRepository(session).is_active(
            record.user_id
        ):
            route = str(getattr(request.scope.get("route"), "path", "<unmatched>"))
            security_event(
                "mfa_enrollment_required",
                user_id=record.user_id,
                route=route,
                reason="no_mfa",
                is_staff=True,
            )
            raise MfaEnrollmentRequiredError
        if self.recent_reauth:
            window = timedelta(seconds=settings.reauth_window_seconds)
            route = str(getattr(request.scope.get("route"), "path", "<unmatched>"))
            ensure_recent(record, window, components.sessions.now(), route=route)
        return Actor(record.user_id, access.roles, granted, record.id_hash)


def require_permission(
    permission: Permission, *alternatives: Permission, recent_reauth: bool = False
) -> params.Depends:
    """Use as `actor: Annotated[Actor, require_permission(Permission.X)]` in a handler.

    `recent_reauth=True` marks a sensitive change: besides the permission the session must
    hold a password or MFA-code check younger than `REAUTH_WINDOW_MINUTES`
    (`403 reauthentication_required`).
    """
    guard: params.Depends = Depends(
        PermissionGuard(permission, *alternatives, recent_reauth=recent_reauth)
    )
    return guard
