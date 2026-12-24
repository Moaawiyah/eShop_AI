"""Auth rate limits (FR-AUTH-006, NFR-SEC-015, SECURITY section 9). All fail closed.

Sign-in counts FAILED attempts: every attempt is charged up front (atomically) and
refunded when the sign-in succeeds. An attempt that is refused is never left on the account
counters, so one address cannot lock an account with attempts it was not allowed to make.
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

import logging
from typing import Annotated

from fastapi import Depends, Request
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import TimeoutError as RedisTimeoutError

from app.modules.auth.dependencies import RequireSignedIn
from app.platform.rate_limit import RateRule
from app.platform.rate_limit_http import (
    RateLimitedError,
    enforce,
    get_limiter,
    get_rules,
    visitor_network,
)

logger = logging.getLogger(__name__)
SignInCharges = list[tuple[RateRule, str]]


async def enforce_sign_in_limits(request: Request, email: str) -> SignInCharges:
    """Charge one attempt; raises 429 when limited. Pass the result to `refund_sign_in`."""
    rules, network = get_rules(request), visitor_network(request)
    return await charge_client_then_account(
        request,
        [(rules.signin_ip, network), (rules.signin_pair, f"{network}|{email}")],
        [(rules.signin_account, email), (rules.signin_account_hourly, email)],
        route="/auth/sign-in",
    )


async def charge_client_then_account(
    request: Request, client: SignInCharges, account: SignInCharges, *, route: str
) -> SignInCharges:
    """Count one attempt against the client's own limits, then the account's.

    An attempt that any limit refuses is not left on an account or user counter, so nobody
    can lock somebody else out with attempts they were not allowed to make.
    """
    await enforce(get_limiter(request), client, route=route)
    charged: SignInCharges = []
    for check in account:
        charged.append(check)
        try:
            await enforce(get_limiter(request), [check], route=route)
        except RateLimitedError:
            await refund_sign_in(request, charged)
            raise
    return client + charged


async def refund_sign_in(request: Request, charges: SignInCharges) -> None:
    """Give charges back (successful or refused attempt). Best effort: a Redis failure here
    only means the attempt is counted like a failure."""
    limiter = get_limiter(request)
    try:
        for rule, identifier in charges:
            await limiter.refund(rule, identifier)
    except (RedisConnectionError, RedisTimeoutError):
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
    return await charge_client_then_account(
        request,
        [(rules.mfa_ip, visitor_network(request))],
        [(rules.mfa_user, f"user:{user_id}")] if user_id is not None else [],
        route="/auth/mfa/verify",
    )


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
