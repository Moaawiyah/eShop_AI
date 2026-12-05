"""Auth rate limits (FR-AUTH-006, NFR-SEC-015, SECURITY section 9). All fail closed.

Sign-in is counted per normalized account AND per client IP, so neither rotating
accounts nor rotating addresses bypasses it; both counters are always updated.
Registration is counted per IP. A Redis outage propagates as the central 503.
Password changes use the same limit, counted per user ID (online guessing of the
current password). Identifiers are hashed before they reach Redis.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request

from app.modules.auth.dependencies import RequireCustomer
from app.platform.rate_limit_http import client_ip, enforce, get_limiter, get_rules


async def enforce_sign_in_limits(request: Request, email: str) -> None:
    rules = get_rules(request)
    await enforce(
        get_limiter(request),
        [(rules.signin_ip, client_ip(request)), (rules.signin_account, email)],
        route="/auth/sign-in",
    )


async def limit_registration(request: Request) -> None:
    await enforce(
        get_limiter(request),
        [(get_rules(request).registration, client_ip(request))],
        route="/auth/register",
    )


async def limit_password_change(request: Request, current: RequireCustomer) -> None:
    rules = get_rules(request)
    await enforce(
        get_limiter(request),
        [(rules.signin_account, f"user:{current.user_id}")],
        route="/auth/password",
    )


RegistrationLimit = Annotated[None, Depends(limit_registration)]
PasswordChangeLimit = Annotated[None, Depends(limit_password_change)]
