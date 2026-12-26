"""Auth rate limits (FR-AUTH-006, NFR-SEC-015, SECURITY section 9). All fail closed.

Sign-in counts FAILED attempts: every attempt is charged up front (atomically) and
refunded when the sign-in succeeds. An attempt that is refused is never counted on the account
windows, so one address cannot lock an account with attempts it was not allowed to make.
Four counters apply:
- per account: 5 per minute and 30 per hour, plain windows that never escalate, so an
  attacker spreading guesses over many addresses gets about 720 a day at most and can
  lock the real user out for at most an hour;
- per (client network, account) pair and per client network: the same limit with
  progressive back-off (lockout doubles up to the cap), so rotating accounts or hammering
  one account from one network is slowed down for that network only.
A client network is one IPv4 address or one IPv6 /64, because a host can rotate through every
address of its /64. Every address-based limit counts it. A Redis outage propagates as the
central 503.
Password changes have their own escalating rule per user ID. Identifiers are hashed
before they reach Redis.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Annotated

from fastapi import Depends, Request
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import TimeoutError as RedisTimeoutError

from app.core.security_events import account_ref, security_event
from app.modules.auth.dependencies import RequireSignedIn
from app.platform.rate_limit import RateRule
from app.platform.rate_limit_http import (
    RateLimitedError,
    enforce,
    enforce_together,
    get_limiter,
    get_rules,
    visitor_network,
)

logger = logging.getLogger(__name__)
SignInCharges = list[tuple[RateRule, str]]


async def enforce_sign_in_limits(request: Request, email: str) -> SignInCharges:
    """Charge one attempt; raises 429 when limited. Pass the result to `refund_sign_in`."""
    rules, network = get_rules(request), visitor_network(request)
    try:
        return await charge_client_then_account(
            request,
            [(rules.signin_ip, network), (rules.signin_pair, f"{network}|{email}")],
            [(rules.signin_account, email), (rules.signin_account_hourly, email)],
            route="/auth/sign-in",
        )
    except RateLimitedError:
        security_event("sign_in_locked", account=account_ref(email), account_email=email)
        raise


async def charge_client_then_account(
    request: Request, client: SignInCharges, account: SignInCharges, *, route: str
) -> SignInCharges:
    """Count one attempt against the client's own limits, then the account's.

    An attempt that any limit refuses is not counted on an account or user window, so nobody
    can use one up with attempts they were not allowed to make. The account windows are checked
    and charged in one step, so a refusal leaves nothing to give back. (The per-user MFA rule
    has back-off: refusing by its own limit sets its lockout and strike.)
    """
    await enforce(get_limiter(request), client, route=route)
    await enforce_together(get_limiter(request), account, route=route)
    return client + account


async def refund_sign_in(request: Request, charges: SignInCharges) -> None:
    """A successful sign-in does not count. Best effort: a Redis failure here only means
    the success is counted like a failure. It runs after the other work of the sign-in, so it
    gets one socket timeout in all: the request stays below the proxy limit even when Redis
    stopped answering just before (the session cleanup may already have waited twice that)."""
    limiter = get_limiter(request)
    try:
        async with asyncio.timeout(request.app.state.settings.redis_timeout_seconds):
            for rule, identifier in charges:
                await limiter.refund(rule, identifier)
    except (RedisConnectionError, RedisTimeoutError, TimeoutError):
        logger.warning("Sign-in rate limit refund skipped: Redis unavailable")


async def limit_guest_session(request: Request) -> None:
    """Charged only when `GET /auth/csrf` is about to create an anonymous session."""
    await enforce(
        get_limiter(request),
        [(get_rules(request).guest_session, visitor_network(request))],
        route="/auth/csrf",
    )


async def limit_registration(request: Request) -> None:
    await enforce(
        get_limiter(request),
        [(get_rules(request).registration, visitor_network(request))],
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
    """Charge one MFA attempt per client network and, when a challenge exists, per user."""
    rules = get_rules(request)
    try:
        return await charge_client_then_account(
            request,
            [(rules.mfa_ip, visitor_network(request))],
            [(rules.mfa_user, f"user:{user_id}")] if user_id is not None else [],
            route="/auth/mfa/verify",
        )
    except RateLimitedError:
        if user_id is not None:  # a second factor is pending or being proved for this account
            security_event("sign_in_locked", user_id=user_id, step="mfa")
        raise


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
    await charge_client_then_account(
        request,
        [(rules.password_reset_ip, visitor_network(request))],
        [(rules.password_reset_account, email)],
        route="/auth/password-reset/request",
    )


async def limit_password_reset_confirm(request: Request) -> None:
    await enforce(
        get_limiter(request),
        [(get_rules(request).password_reset_confirm, visitor_network(request))],
        route="/auth/password-reset/confirm",
    )


PasswordResetConfirmLimit = Annotated[None, Depends(limit_password_reset_confirm)]
