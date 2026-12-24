"""Auth endpoints under `/api/v1/auth` (FR-AUTH-001 to 008): thin handlers over `AuthService`."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request, Response

from app.core.permissions import permissions_for
from app.core.settings_auth import AuthSettings
from app.modules.auth.cookies import (
    clear_session_cookie,
    set_mfa_pending_cookie,
    set_session_cookie,
)
from app.modules.auth.dependencies import (
    AuthServiceDep,
    Components,
    CurrentSession,
    RequireSignedIn,
)
from app.modules.auth.devices import device_label
from app.modules.auth.mfa_router import reauth_router
from app.modules.auth.mfa_router import router as mfa_router
from app.modules.auth.password_reset_router import router as password_reset_router
from app.modules.auth.rate_limits import (
    PasswordChangeLimit,
    RegistrationLimit,
    enforce_sign_in_limits,
    limit_guest_session,
    refund_sign_in,
)
from app.modules.auth.schemas import (
    CsrfResponse,
    PasswordChangeRequest,
    RegisterRequest,
    RegisterResponse,
    SessionResponse,
    SignInRequest,
    SignInResponse,
    UserResponse,
)
from app.modules.auth.service import MfaChallenge
from app.modules.auth.sessions_router import router as sessions_router

REGISTER_MESSAGE = (
    "If the address can be registered, the account has been created. You can now sign in."
)
PROBLEMS: dict[int | str, dict[str, Any]] = {
    401: {"description": "Not signed in, or invalid credentials (problem details)."},
    422: {"description": "Invalid request or password not accepted (problem details)."},
    429: {"description": "Rate limit exceeded; see Retry-After (problem details)."},
    503: {"description": "Session store unavailable (problem details)."},
}


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


def _settings(request: Request) -> AuthSettings:
    settings: AuthSettings = request.app.state.settings
    return settings


router = APIRouter(prefix="/auth", tags=["auth"], dependencies=[Depends(_no_store)])
router.include_router(sessions_router)
router.include_router(mfa_router)
router.include_router(reauth_router)
router.include_router(password_reset_router)


def _device(request: Request) -> str:
    return device_label(request.headers.get("user-agent"))


@router.get(
    "/csrf",
    operation_id="auth_get_csrf_token",
    summary="CSRF token of the current session (creates a guest session when needed)",
    response_model=CsrfResponse,
    responses={429: PROBLEMS[429], 503: PROBLEMS[503]},
)
async def get_csrf_token(
    request: Request, response: Response, current: CurrentSession, components: Components
) -> CsrfResponse:
    if current is not None:
        return CsrfResponse(csrf_token=current.csrf_token)
    await limit_guest_session(request)
    issued = await components.sessions.create()
    set_session_cookie(response, _settings(request), issued.token)
    return CsrfResponse(csrf_token=issued.record.csrf_token)


@router.get(
    "/session",
    operation_id="auth_get_session",
    summary="Whether the caller is signed in, who, and their back-office roles and permissions",
    response_model=SessionResponse,
    responses={503: PROBLEMS[503]},
)
async def get_session(current: CurrentSession, service: AuthServiceDep) -> SessionResponse:
    user = await service.current_user(current)
    if user is None:
        return SessionResponse(authenticated=False, user=None)
    roles = sorted(await service.roles_of(user.id))
    permissions = sorted(permissions_for(roles))
    return SessionResponse(
        authenticated=True,
        user=UserResponse(email=user.email, display_name=user.display_name),
        roles=[str(role) for role in roles],
        permissions=[str(p) for p in permissions],
    )


@router.post(
    "/register",
    operation_id="auth_register",
    summary="Register an account (identical response whether or not the email exists)",
    status_code=202,
    response_model=RegisterResponse,
    responses={422: PROBLEMS[422], 429: PROBLEMS[429]},
)
async def register(
    body: RegisterRequest, service: AuthServiceDep, _: RegistrationLimit
) -> RegisterResponse:
    await service.register(email=body.email, display_name=body.display_name, password=body.password)
    return RegisterResponse(message=REGISTER_MESSAGE)


@router.post(
    "/sign-in",
    operation_id="auth_sign_in",
    summary="Sign in; issues a new session (the previous one is discarded)",
    response_model=SignInResponse,
    responses={401: PROBLEMS[401], 429: PROBLEMS[429], 503: PROBLEMS[503]},
)
async def sign_in(
    body: SignInRequest,
    request: Request,
    response: Response,
    current: CurrentSession,
    service: AuthServiceDep,
) -> SignInResponse:
    charges = await enforce_sign_in_limits(request, body.email)
    result = await service.sign_in(
        email=body.email, password=body.password, previous=current, device=_device(request)
    )
    await refund_sign_in(request, charges)  # only failures count (the password was right)
    if isinstance(result, MfaChallenge):
        set_mfa_pending_cookie(response, _settings(request), result.token)
        return SignInResponse(mfa_required=True)
    set_session_cookie(response, _settings(request), result.session.token)
    user = result.user
    return SignInResponse(user=UserResponse(email=user.email, display_name=user.display_name))


@router.post(
    "/sign-out",
    operation_id="auth_sign_out",
    summary="Sign out: deletes the session and clears the cookie",
    status_code=204,
    response_class=Response,
)
async def sign_out(
    request: Request, response: Response, current: CurrentSession, service: AuthServiceDep
) -> None:
    await service.sign_out(current)
    clear_session_cookie(response, _settings(request))


@router.post(
    "/password",
    operation_id="auth_change_password",
    summary="Change the password; revokes all sessions and issues a fresh one",
    status_code=204,
    response_class=Response,
    responses={
        400: {"description": "Current password incorrect (problem details)."},
        **{code: PROBLEMS[code] for code in (401, 422, 429, 503)},
    },
)
async def change_password(
    body: PasswordChangeRequest,
    request: Request,
    response: Response,
    current: RequireSignedIn,
    service: AuthServiceDep,
    _: PasswordChangeLimit,
) -> None:
    issued = await service.change_password(
        current,
        current_password=body.current_password,
        new_password=body.new_password,
        device=_device(request),
    )
    set_session_cookie(response, _settings(request), issued.token)
