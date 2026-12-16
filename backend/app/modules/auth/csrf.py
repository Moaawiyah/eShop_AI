"""CSRF protection: synchronizer token bound to the session (ADR-0004, SECURITY section 6).

Applied as a dependency of the whole `/api/v1` router rather than as
middleware: the session it loads is shared with the endpoint through
`get_current_session` (Redis is read once per request), only matched routes
are affected, and the 403 problem carries the usual correlation ID. Safe
methods never touch the session store, so catalog reads keep working while
Redis is down. Health endpoints live
outside `/api/v1` and are exempt. Failures also cover requests without any
session: clients call `GET /api/v1/auth/csrf` first.
"""

from __future__ import annotations

import hmac

from fastapi import Request

from app.core.errors import AppError
from app.core.http import UNSAFE_METHODS
from app.core.security_events import security_event
from app.database.session import SessionDep
from app.modules.auth.dependencies import Components, get_current_session
from app.modules.auth.sessions import SessionRecord

CSRF_HEADER = "x-csrf-token"
MAX_TOKEN_LENGTH = 256


class CsrfFailedError(AppError):
    status_code = 403
    code = "csrf_failed"
    title = "CSRF validation failed"

    def __init__(self) -> None:
        super().__init__("The request could not be verified. Reload the page and try again.")


def tokens_match(supplied: str | None, expected: str) -> bool:
    """Constant-time comparison; missing, oversized or non-ASCII input never matches."""
    if not supplied or len(supplied) > MAX_TOKEN_LENGTH or not supplied.isascii():
        return False
    return hmac.compare_digest(supplied.encode(), expected.encode())


def csrf_rejection_reason(supplied: str | None, record: SessionRecord | None) -> str | None:
    """Why a request must be rejected, or None when it is acceptable."""
    if record is None:
        return "no_session"
    if not supplied:
        return "missing_token"
    return None if tokens_match(supplied, record.csrf_token) else "invalid_token"


async def verify_csrf(request: Request, components: Components, db: SessionDep) -> None:
    """Reject unsafe requests whose `X-CSRF-Token` does not match the session's token."""
    if request.method not in UNSAFE_METHODS:
        return
    current = await get_current_session(request, components, db)
    reason = csrf_rejection_reason(request.headers.get(CSRF_HEADER), current)
    if reason is not None:
        route = getattr(request.scope.get("route"), "path", "<unmatched>")
        security_event("csrf_failed", reason=reason, method=request.method, route=str(route))
        raise CsrfFailedError
