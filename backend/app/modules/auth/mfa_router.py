"""MFA endpoints under `/api/v1/auth` (SHOP-047, FR-AUTH-010): enrollment, verify, recovery.

Staff only (except `verify`, which belongs to the sign-in). The TOTP secret and recovery codes
appear in exactly one response each and never in logs or audit entries.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request, Response

from app.core.security_events import security_event
from app.database.session import SessionDep
from app.modules.auth import session_management as management
from app.modules.auth.cookies import clear_mfa_pending_cookie, set_session_cookie
from app.modules.auth.dependencies import (
    Components,
    CurrentSession,
    MfaFlowsDep,
    MfaServiceDep,
    RequireSignedIn,
    RequireStaff,
)
from app.modules.auth.mfa_service import InvalidMfaCodeError, MfaNotEnabledError
from app.modules.auth.rate_limits import PasswordChangeLimit, enforce_mfa_limits, refund_sign_in
from app.modules.auth.reauth import RecentReauth
from app.modules.auth.schemas import (
    MfaCodeRequest,
    MfaDisableRequest,
    MfaEnrollRequest,
    MfaEnrollResponse,
    MfaRecoveryCodesResponse,
    MfaStatusResponse,
    ReauthenticateRequest,
    SignInResponse,
    UserResponse,
)
from app.modules.auth.sessions import SessionRecord
from app.platform import audit
from app.platform.audit import AuditActor, ChangeSet

PROBLEMS: dict[int | str, dict[str, Any]] = {
    400: {"description": "Wrong code or password (problem details)."},
    401: {"description": "Not signed in, or the MFA sign-in expired or the code is wrong."},
    403: {"description": "Staff only, CSRF failure, or `reauthentication_required`."},
    409: {"description": "MFA already enabled, not enabled, or enrollment not started."},
    429: {"description": "Rate limit exceeded; see Retry-After (problem details)."},
    503: {"description": "MFA is not configured on this server (`mfa_not_configured`)."},
}
router = APIRouter(prefix="/mfa")
reauth_router = APIRouter()


async def _audit(db: SessionDep, user_id: int, action: str, changes: ChangeSet) -> None:
    await audit.record(db, AuditActor.user(user_id), action, "user", user_id, changes)
    await db.commit()


def _owner(record: SessionRecord) -> int:
    return record.user_id or 0  # RequireSignedIn guarantees a user


@router.get(
    "",
    operation_id="auth_mfa_status",
    summary="MFA status of the signed-in back-office user",
    response_model=MfaStatusResponse,
    responses={code: PROBLEMS[code] for code in (401, 403)},
)
async def mfa_status(current: RequireStaff, mfa: MfaServiceDep) -> MfaStatusResponse:
    status = await mfa.status(_owner(current))
    return MfaStatusResponse(
        enabled=status.enabled,
        enrollment_pending=status.enrollment_pending,
        recovery_codes_remaining=status.recovery_codes_remaining,
    )


@router.post(
    "/enroll",
    operation_id="auth_mfa_enroll",
    summary="Start enrollment (re-authenticates with the password); returns the secret ONCE",
    response_model=MfaEnrollResponse,
    responses={code: PROBLEMS[code] for code in (400, 401, 403, 409, 429, 503)},
)
async def enroll(
    body: MfaEnrollRequest,
    current: RequireStaff,
    flows: MfaFlowsDep,
    mfa: MfaServiceDep,
    response: Response,
    _: PasswordChangeLimit,
) -> MfaEnrollResponse:
    response.headers["Cache-Control"] = "no-store"
    user = await flows.reauthenticate(current, password=body.password, code=None)
    enrollment = await mfa.begin_enrollment(user.id, user.email)
    await mfa.repository.commit()
    return MfaEnrollResponse(secret=enrollment.secret, otpauth_uri=enrollment.otpauth_uri)


@router.post(
    "/confirm",
    operation_id="auth_mfa_confirm",
    summary="Activate MFA with a valid code; returns 10 single-use recovery codes ONCE",
    response_model=MfaRecoveryCodesResponse,
    responses={code: PROBLEMS[code] for code in (400, 401, 403, 409, 429, 503)},
)
async def confirm(
    body: MfaCodeRequest,
    current: RequireStaff,
    components: Components,
    mfa: MfaServiceDep,
    db: SessionDep,
    _: PasswordChangeLimit,
) -> MfaRecoveryCodesResponse:
    user_id = _owner(current)
    codes = await mfa.confirm_enrollment(user_id, body.code)
    await _audit(db, user_id, "mfa.enroll", {"mfa_enabled": {"before": False, "after": True}})
    # Sessions that never saw the second factor must not outlive its activation.
    await management.revoke_others(components.sessions, user_id, current)
    security_event("mfa_enabled", user_id=user_id)
    return MfaRecoveryCodesResponse(recovery_codes=codes)


@router.post(
    "/verify",
    operation_id="auth_mfa_verify",
    summary="Complete a sign-in with a TOTP or recovery code (needs the pending-sign-in cookie)",
    response_model=SignInResponse,
    responses={code: PROBLEMS[code] for code in (401, 403, 429, 503)},
)
async def verify(
    body: MfaCodeRequest,
    request: Request,
    response: Response,
    current: CurrentSession,
    components: Components,
    flows: MfaFlowsDep,
) -> SignInResponse:
    settings = request.app.state.settings
    token = request.cookies.get(settings.mfa_pending_cookie_name, "")
    challenge = await components.pending.peek(token)
    charges = await enforce_mfa_limits(request, challenge.user_id if challenge else None)
    result = await flows.complete_sign_in(token, body.code, current)
    await refund_sign_in(request, charges)  # only failures count
    set_session_cookie(response, settings, result.session.token)
    clear_mfa_pending_cookie(response, settings)
    user = result.user
    return SignInResponse(user=UserResponse(email=user.email, display_name=user.display_name))


@router.post(
    "/disable",
    operation_id="auth_mfa_disable",
    summary="Disable MFA (needs the password, a current code and recent re-authentication)",
    status_code=204,
    response_class=Response,
    responses={code: PROBLEMS[code] for code in (400, 401, 403, 409, 429)},
)
async def disable(
    body: MfaDisableRequest,
    current: RequireStaff,
    _fresh: RecentReauth,
    flows: MfaFlowsDep,
    mfa: MfaServiceDep,
    db: SessionDep,
    _: PasswordChangeLimit,
) -> None:
    user = await flows.reauthenticate(current, password=body.password, code=None)
    if not await mfa.check_code(user.id, body.code):
        security_event("mfa_disable_failed", user_id=user.id)
        raise InvalidMfaCodeError(400)
    await mfa.disable(user.id)
    await _audit(db, user.id, "mfa.disable", {"mfa_enabled": {"before": True, "after": False}})
    security_event("mfa_disabled", user_id=user.id)


@router.post(
    "/recovery-codes",
    operation_id="auth_mfa_regenerate_recovery_codes",
    summary=(
        "Replace the recovery codes: needs recent re-authentication AND a current TOTP or "
        "recovery code (a password alone must not mint a second factor); returns them ONCE"
    ),
    response_model=MfaRecoveryCodesResponse,
    responses={code: PROBLEMS[code] for code in (400, 401, 403, 409, 429, 503)},
)
async def regenerate_recovery_codes(
    body: MfaCodeRequest,
    request: Request,
    current: RequireStaff,
    _fresh: RecentReauth,
    components: Components,
    mfa: MfaServiceDep,
    db: SessionDep,
    response: Response,
) -> MfaRecoveryCodesResponse:
    response.headers["Cache-Control"] = "no-store"
    user_id = _owner(current)
    if not (await mfa.status(user_id)).enabled:
        raise MfaNotEnabledError
    charges = await enforce_mfa_limits(request, user_id)
    if not await mfa.check_code(user_id, body.code):  # replay-protected, single use
        security_event("mfa_regenerate_failed", user_id=user_id)
        raise InvalidMfaCodeError(400)
    await refund_sign_in(request, charges)  # only failures count
    codes = await mfa.regenerate_recovery_codes(user_id)
    # A hijacked session must not outlive the regeneration it may have triggered.
    await management.revoke_others(components.sessions, user_id, current)
    await _audit(db, user_id, "mfa.recovery_regenerate", {"codes_issued": {"after": len(codes)}})
    return MfaRecoveryCodesResponse(recovery_codes=codes)


@reauth_router.post(
    "/reauthenticate",
    operation_id="auth_reauthenticate",
    summary="Prove your identity again (password or TOTP/recovery code) for sensitive changes",
    status_code=204,
    response_class=Response,
    responses={code: PROBLEMS[code] for code in (400, 401, 403, 429)},
)
async def reauthenticate(
    body: ReauthenticateRequest,
    current: RequireSignedIn,
    flows: MfaFlowsDep,
    _: PasswordChangeLimit,
) -> None:
    await flows.reauthenticate(current, password=body.password, code=body.code)
