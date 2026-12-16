"""Password reset endpoints (FR-AUTH-009): public, CSRF-protected, rate limited, no enumeration."""

from __future__ import annotations

import asyncio
import time
from datetime import timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, Response

from app.core.settings import Settings
from app.database.session import SessionDep
from app.modules.auth.dependencies import Components
from app.modules.auth.password_reset import PasswordResetService
from app.modules.auth.rate_limits import PasswordResetConfirmLimit, limit_password_reset_request
from app.modules.auth.schemas import (
    PasswordResetConfirmRequest,
    PasswordResetRequest,
    PasswordResetRequestResponse,
)
from app.modules.users import UsersService
from app.platform.flags import Flag
from app.platform.jobs import JobQueue, RetryPolicy
from app.platform.notifications import NotificationManager

REQUEST_MESSAGE = (
    "If an account exists for that address, we have sent password reset instructions to it."
)
PROBLEMS: dict[int | str, dict[str, Any]] = {
    400: {"description": "The reset link is invalid, expired or already used (problem details)."},
    422: {"description": "Invalid request or password not accepted (problem details)."},
    429: {"description": "Rate limit exceeded; see Retry-After (problem details)."},
    503: {"description": "Session store unavailable (problem details)."},
}
router = APIRouter(prefix="/password-reset", tags=["auth"])


def get_password_reset_service(
    request: Request, session: SessionDep, components: Components
) -> PasswordResetService:
    settings: Settings = request.app.state.settings
    notifications: NotificationManager = request.app.state.notifications
    return PasswordResetService(
        session,
        UsersService(session),
        components.passwords,
        components.sessions,
        notifications,
        JobQueue(RetryPolicy(max_attempts=settings.job_max_attempts)),
        enabled=request.app.state.flags.is_enabled(Flag.NOTIFICATIONS),
        public_url=settings.app_public_url,
        ttl=timedelta(minutes=settings.password_reset_ttl_minutes),
    )


ResetService = Annotated[PasswordResetService, Depends(get_password_reset_service)]


@router.post(
    "/request",
    operation_id="auth_request_password_reset",
    summary="Request a password reset email (identical response whether or not the account exists)",
    status_code=202,
    response_model=PasswordResetRequestResponse,
    responses={422: PROBLEMS[422], 429: PROBLEMS[429], 503: PROBLEMS[503]},
)
async def request_password_reset(
    body: PasswordResetRequest, request: Request, service: ResetService, response: Response
) -> PasswordResetRequestResponse:
    response.headers["Cache-Control"] = "no-store"
    await limit_password_reset_request(request, body.email)
    started = time.monotonic()
    await service.request(body.email)
    floor = request.app.state.settings.password_reset_min_response_ms / 1000
    await asyncio.sleep(max(0.0, floor - (time.monotonic() - started)))
    return PasswordResetRequestResponse(message=REQUEST_MESSAGE)


@router.post(
    "/confirm",
    operation_id="auth_confirm_password_reset",
    summary="Set a new password with a reset token; ends every session of the account",
    status_code=204,
    response_class=Response,
    responses={
        400: PROBLEMS[400],
        422: PROBLEMS[422],
        429: PROBLEMS[429],
        503: PROBLEMS[503],
    },
)
async def confirm_password_reset(
    body: PasswordResetConfirmRequest,
    service: ResetService,
    response: Response,
    _: PasswordResetConfirmLimit,
) -> None:
    response.headers["Cache-Control"] = "no-store"
    await service.confirm(body.token, body.new_password)
