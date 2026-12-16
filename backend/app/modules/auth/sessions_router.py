"""Self-service session management (SHOP-048, FR-AUTH-004): `/api/v1/auth/sessions`.

Own sessions only: every lookup is scoped to the caller's session set, so another user's
ID and an unknown ID are indistinguishable (404). Writes need CSRF (the `/api/v1` router
dependency) and are rate limited per user. Staff revocations are also audited as
`session.revoke`. This is not an admin route, so the admin audit-registry guard does not
apply: the entry is written explicitly here (no secret, only the public ID and a count).
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request, Response

from app.core.security_events import security_event
from app.database.session import SessionDep
from app.modules.auth import session_management as management
from app.modules.auth.cookies import clear_session_cookie
from app.modules.auth.dependencies import Components, RequireSignedIn
from app.modules.auth.errors import NotAuthenticatedError, SessionNotFoundError
from app.modules.auth.rate_limits import SessionWriteLimit
from app.modules.auth.schemas import RevokeOthersResponse, SessionInfo, SessionListResponse
from app.modules.auth.sessions import SessionRecord
from app.platform import audit
from app.platform.audit import AuditActor, ChangeSet

PROBLEMS: dict[int | str, dict[str, Any]] = {
    401: {"description": "Not signed in (problem details)."},
    403: {"description": "CSRF validation failed (problem details)."},
    404: {"description": "No such session of yours (problem details)."},
    429: {"description": "Rate limit exceeded; see Retry-After (problem details)."},
}
MAX_PUBLIC_ID = 64
SESSION_REVOKE_ACTION = "session.revoke"  # auth must not import the admin module
router = APIRouter(prefix="/sessions")


def _owner(current: SessionRecord) -> int:
    if current.user_id is None:  # unreachable behind RequireSignedIn; keeps the types honest
        raise NotAuthenticatedError
    return current.user_id


def _info(record: SessionRecord, current: SessionRecord) -> SessionInfo:
    return SessionInfo(
        id=record.public_id,
        created_at=record.created_at,
        last_seen_at=record.last_seen_at,
        device=record.device,
        current=record.id_hash == current.id_hash,
    )


async def _audit_staff(
    db: SessionDep, current: SessionRecord, target: str, changes: ChangeSet
) -> None:
    if current.is_staff and current.user_id is not None:
        actor = AuditActor.user(current.user_id)
        await audit.record(db, actor, SESSION_REVOKE_ACTION, "session", target, changes)
        await db.commit()


@router.get(
    "",
    operation_id="auth_list_sessions",
    summary="The caller's active sessions (own sessions only; no tokens or IP addresses)",
    response_model=SessionListResponse,
    responses={401: PROBLEMS[401]},
)
async def list_sessions(current: RequireSignedIn, components: Components) -> SessionListResponse:
    user_id = _owner(current)
    records = await management.list_sessions(
        components.sessions, user_id, current.credential_version
    )
    return SessionListResponse(sessions=[_info(r, current) for r in records])


@router.post(
    "/revoke-others",
    operation_id="auth_revoke_other_sessions",
    summary="Revoke every session of the caller except the current one",
    response_model=RevokeOthersResponse,
    responses={code: PROBLEMS[code] for code in (401, 403, 429)},
)
async def revoke_other_sessions(
    current: RequireSignedIn, components: Components, db: SessionDep, _: SessionWriteLimit
) -> RevokeOthersResponse:
    user_id = _owner(current)
    revoked = await management.revoke_others(components.sessions, user_id, current)
    security_event("sessions_revoked_others", user_id=user_id, count=revoked)
    await _audit_staff(db, current, "others", {"revoked": {"before": None, "after": revoked}})
    return RevokeOthersResponse(revoked=revoked)


@router.delete(
    "/{public_id}",
    operation_id="auth_revoke_session",
    summary="Revoke one of the caller's sessions (revoking the current one signs out)",
    status_code=204,
    response_class=Response,
    responses={code: PROBLEMS[code] for code in (401, 403, 404, 429)},
)
async def revoke_session(
    public_id: str,
    request: Request,
    response: Response,
    current: RequireSignedIn,
    components: Components,
    db: SessionDep,
    _: SessionWriteLimit,
) -> None:
    user_id = _owner(current)
    store = components.sessions
    revoked = await management.revoke_one(
        store, user_id, public_id[:MAX_PUBLIC_ID], current.credential_version
    )
    if revoked is None:
        raise SessionNotFoundError
    is_current = revoked.id_hash == current.id_hash
    security_event("session_revoked", user_id=user_id, own_current=is_current)
    await _audit_staff(
        db, current, revoked.public_id, {"was_current": {"before": None, "after": is_current}}
    )
    if is_current:
        clear_session_cookie(response, request.app.state.settings)
