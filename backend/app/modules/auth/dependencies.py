"""Auth dependencies: the public interface other modules use (ARCHITECTURE 3.3).

`CurrentSession` is optional (None without a valid session) and refreshes the
session; `RequireCustomer` answers 401 unless a user is signed in and 403 for a back-office
(staff) session: back-office accounts are not shoppers (PRD section 5). `RequireSignedIn`
accepts any signed-in user (password change). Permission checks live in
`app.modules.auth.authorization`.
Redis outages surface as the central 503 problem.

Every authenticated request also compares the session's credential version with the one of the
ACTIVE user in the database (one indexed read of one column, on the request's own database
session). A password change, a role change and disabling an account commit a new version in their
own transaction, and a disabled or missing account has none, so older sessions stop working at once,
even if the Redis revocation and the durable job have not run yet (SECURITY 5.2). If the database
cannot answer, the request fails: access is never granted from Redis alone.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request

from app.core.security_events import security_event
from app.database.session import SessionDep
from app.modules.auth.components import AuthComponents, get_auth_components
from app.modules.auth.errors import NotAuthenticatedError, PermissionDeniedError, StaffAccountError
from app.modules.auth.mfa_flows import MfaFlows
from app.modules.auth.mfa_repository import MfaRepository
from app.modules.auth.mfa_service import MfaService
from app.modules.auth.service import AuthService
from app.modules.auth.sessions import SessionRecord
from app.modules.users import UsersService

Components = Annotated[AuthComponents, Depends(get_auth_components)]


async def get_current_session(
    request: Request, components: Components, db: SessionDep
) -> SessionRecord | None:
    """Load (and refresh) the session once per request; later calls reuse the result.

    A session is deleted and treated as absent when the account is disabled or gone, or when its
    credential version differs from the database (the password or a role changed or the account
    was disabled after it was issued).
    """
    if hasattr(request.state, "auth_session"):
        cached: SessionRecord | None = request.state.auth_session
        return cached
    name = request.app.state.settings.session_cookie_name
    token = request.cookies.get(name)
    record = await components.sessions.load(token) if token else None
    if record is not None and record.user_id is not None:
        current = await UsersService(db).active_credential_version(record.user_id)
        if current != record.credential_version:
            await components.sessions.delete_hash(record.id_hash)
            reason = "inactive_account" if current is None else "credential_version"
            security_event(f"session_rejected_{reason}", user_id=record.user_id)
            record = None
    request.state.auth_session = record
    return record


CurrentSession = Annotated[SessionRecord | None, Depends(get_current_session)]


def require_signed_in(record: CurrentSession) -> SessionRecord:
    if record is None or record.user_id is None:
        raise NotAuthenticatedError
    return record


RequireSignedIn = Annotated[SessionRecord, Depends(require_signed_in)]


def require_customer(record: RequireSignedIn) -> SessionRecord:
    if record.is_staff:
        raise StaffAccountError
    return record


RequireCustomer = Annotated[SessionRecord, Depends(require_customer)]


def build_mfa_service(session: SessionDep, components: AuthComponents) -> MfaService:
    return MfaService(MfaRepository(session), components.secret_box, components.sessions.now)


def get_mfa_service(session: SessionDep, components: Components) -> MfaService:
    return build_mfa_service(session, components)


MfaServiceDep = Annotated[MfaService, Depends(get_mfa_service)]


def get_mfa_flows(session: SessionDep, components: Components) -> MfaFlows:
    return MfaFlows(
        UsersService(session),
        components.passwords,
        components.sessions,
        components.pending,
        build_mfa_service(session, components),
    )


MfaFlowsDep = Annotated[MfaFlows, Depends(get_mfa_flows)]


def require_staff(request: Request, record: RequireSignedIn) -> SessionRecord:
    if not record.is_staff:
        route = str(getattr(request.scope.get("route"), "path", "<unmatched>"))
        security_event(
            "authorization_denied",
            user_id=record.user_id,
            route=route,
            reason="not_staff_session",
            is_staff=False,
        )
        raise PermissionDeniedError
    return record


RequireStaff = Annotated[SessionRecord, Depends(require_staff)]


def get_auth_service(session: SessionDep, components: Components) -> AuthService:
    return AuthService(
        UsersService(session),
        components.passwords,
        components.sessions,
        components.sign_in_hooks,
        session_end_hooks=components.session_end_hooks,
        mfa=build_mfa_service(session, components),
        pending=components.pending,
    )


AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]
