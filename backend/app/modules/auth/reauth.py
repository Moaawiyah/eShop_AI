"""Recent re-authentication for sensitive changes (SHOP-047, SECURITY section 6).

A session records when its user last proved their identity (password at sign-in, or a password
or MFA code via `POST /auth/reauthenticate`). Sensitive operations call `ensure_recent` and
get `403 reauthentication_required` when that check is older than `REAUTH_WINDOW_MINUTES`.
The server enforces it; the frontend only reacts to the error code.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Annotated

from fastapi import Depends, Request

from app.core.security_events import security_event
from app.modules.auth.dependencies import Components, RequireSignedIn
from app.modules.auth.errors import ReauthenticationRequiredError
from app.modules.auth.sessions import SessionRecord


def ensure_recent(record: SessionRecord, window: timedelta, now: datetime, *, route: str) -> None:
    fresh = record.reauthenticated_at
    if fresh is None or now - fresh > window:
        security_event("reauthentication_required", user_id=record.user_id, route=route)
        raise ReauthenticationRequiredError


async def require_recent_reauth(
    request: Request, record: RequireSignedIn, components: Components
) -> None:
    window = timedelta(seconds=request.app.state.settings.reauth_window_seconds)
    route = str(getattr(request.scope.get("route"), "path", "<unmatched>"))
    ensure_recent(record, window, components.sessions.now(), route=route)


RecentReauth = Annotated[None, Depends(require_recent_reauth)]
