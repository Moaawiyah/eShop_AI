"""Auth rate limits (FR-AUTH-006, NFR-SEC-015, SECURITY section 9). All fail closed.

Sign-in counts FAILED attempts: every attempt is charged up front (atomically) and
refunded when the sign-in succeeds. Four counters apply:
- per account: 5 per minute and 30 per hour, plain windows that never escalate, so an
  attacker spreading guesses over many addresses gets about 720 a day at most and can
  lock the real user out for at most an hour;
- per (client IP, account) pair and per client IP: the same limit with progressive
  back-off (lockout doubles up to the cap), so rotating accounts or hammering one
  account from one address is slowed down for that address only.
Registration and password resets are counted per client network: one IPv4 address or one IPv6
/64, because a host can rotate through every address of its /64. A Redis outage propagates as
the central 503.
Password changes have their own escalating rule per user ID. Identifiers are hashed
before they reach Redis.
"""

from __future__ import annotations

import logging
from typing import Annotated

from fastapi import Depends, Request
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import TimeoutError as RedisTimeoutError

from app.modules.auth.dependencies import RequireSignedIn
from app.platform.client_network import client_network
from app.platform.rate_limit import RateRule
from app.platform.rate_limit_http import client_ip, enforce, get_limiter, get_rules

logger = logging.getLogger(__name__)
SignInCharges = list[tuple[RateRule, str]]


def _visitor(request: Request) -> str:
    return client_network(client_ip(request))


async def enforce_sign_in_limits(request: Request, email: str) -> SignInCharges:
    """Charge one attempt; raises 429 when limited. Pass the result to `refund_sign_in`."""
    rules, ip = get_rules(request), client_ip(request)
    charges: SignInCharges = [
        (rules.signin_ip, ip),
        (rules.signin_pair, f"{ip}|{email}"),
        (rules.signin_account, email),
        (rules.signin_account_hourly, email),
    ]
    await enforce(get_limiter(request), charges, route="/auth/sign-in")
    return charges


async def refund_sign_in(request: Request, charges: SignInCharges) -> None:
    """A successful sign-in does not count. Best effort: a Redis failure here only means
    the success is counted like a failure."""
    limiter = get_limiter(request)
    try:
        for rule, identifier in charges:
            await limiter.refund(rule, identifier)
    except (RedisConnectionError, RedisTimeoutError):
        logger.warning("Sign-in rate limit refund skipped: Redis unavailable")


async def limit_registration(request: Request) -> None:
    await enforce(
        get_limiter(request),
        [(get_rules(request).registration, _visitor(request))],
        route="/auth/register",
    )


async def limit_password_change(request: Request, current: RequireSignedIn) -> None:
    rules = get_rules(request)
    await enforce(
        get_limiter(request),
        [(rules.password_change, f"user:{current.user_id}")],
        route="/auth/password",
    )


async def enforce_mfa_limits(request: Request, user_id: int | None) -> SignInCharges:
    """Charge one MFA attempt per client IP and, when a challenge exists, per user."""
    rules = get_rules(request)
    charges: SignInCharges = [(rules.mfa_ip, client_ip(request))]
    if user_id is not None:
        charges.append((rules.mfa_user, f"user:{user_id}"))
    await enforce(get_limiter(request), charges, route="/auth/mfa/verify")
    return charges


async def limit_session_write(request: Request, current: RequireSignedIn) -> None:
    await enforce(
        get_limiter(request),
        [(get_rules(request).session_write, f"user:{current.user_id}")],
        route="/auth/sessions",
    )


SessionWriteLimit = Annotated[None, Depends(limit_session_write)]
RegistrationLimit = Annotated[None, Depends(limit_registration)]
PasswordChangeLimit = Annotated[None, Depends(limit_password_change)]


async def limit_password_reset_request(request: Request, email: str) -> None:
    """Per client network and per account address; unknown addresses are counted the same."""
    rules = get_rules(request)
    await enforce(
        get_limiter(request),
        [(rules.password_reset_ip, _visitor(request)), (rules.password_reset_account, email)],
        route="/auth/password-reset/request",
    )


async def limit_password_reset_confirm(request: Request) -> None:
    await enforce(
        get_limiter(request),
        [(get_rules(request).password_reset_confirm, _visitor(request))],
        route="/auth/password-reset/confirm",
    )


PasswordResetConfirmLimit = Annotated[None, Depends(limit_password_reset_confirm)]
