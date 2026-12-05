"""Auth dependencies: the public interface other modules use (ARCHITECTURE 3.3).

`CurrentSession` is optional (None without a valid session) and refreshes the
session; `RequireCustomer` answers 401 unless a customer is signed in.
Redis outages surface as the central 503 problem.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request

from app.database.session import SessionDep
from app.modules.auth.components import AuthComponents, get_auth_components
from app.modules.auth.errors import NotAuthenticatedError
from app.modules.auth.service import AuthService
from app.modules.auth.sessions import CUSTOMER_ROLE, SessionRecord
from app.modules.users import UsersService

Components = Annotated[AuthComponents, Depends(get_auth_components)]


async def get_current_session(request: Request, components: Components) -> SessionRecord | None:
    """Load (and refresh) the session once per request; later calls reuse the result."""
    if hasattr(request.state, "auth_session"):
        cached: SessionRecord | None = request.state.auth_session
        return cached
    name = request.app.state.settings.session_cookie_name
    token = request.cookies.get(name)
    record = await components.sessions.load(token) if token else None
    request.state.auth_session = record
    return record


CurrentSession = Annotated[SessionRecord | None, Depends(get_current_session)]


def require_customer(record: CurrentSession) -> SessionRecord:
    if record is None or record.user_id is None or record.role != CUSTOMER_ROLE:
        raise NotAuthenticatedError
    return record


RequireCustomer = Annotated[SessionRecord, Depends(require_customer)]


def get_auth_service(session: SessionDep, components: Components) -> AuthService:
    return AuthService(
        UsersService(session), components.passwords, components.sessions, components.sign_in_hooks
    )


AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]
