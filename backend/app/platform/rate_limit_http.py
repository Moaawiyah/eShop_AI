"""HTTP side of the inbound rate limits (SHOP-033): 429 problems and shared dependencies.

Fail-closed for authentication (a Redis error propagates and becomes the central
503); fail-open with a warning for catalog search (ARCHITECTURE 12.5).
"""

from __future__ import annotations

import logging
from typing import Annotated

from fastapi import Depends, Request
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import TimeoutError as RedisTimeoutError

from app.core.errors import AppError
from app.core.security_events import security_event
from app.core.telemetry import metrics
from app.core.telemetry.catalog import RATE_LIMITED
from app.platform.client_network import client_network
from app.platform.rate_limit import RateDecision, RateLimiter, RateRule, RateRules

logger = logging.getLogger(__name__)
UNKNOWN_CLIENT = "unknown"


class RateLimitedError(AppError):
    status_code = 429
    code = "rate_limited"
    title = "Too many requests"

    def __init__(self, retry_after_seconds: int) -> None:
        super().__init__("Too many requests. Please wait before trying again.")
        self.headers = {"Retry-After": str(retry_after_seconds)}


def client_ip(request: Request) -> str:
    """The client address. Uvicorn has already applied X-Forwarded-For, but only
    when the direct peer is in FORWARDED_ALLOW_IPS (`app.__main__`)."""
    return request.client.host if request.client else UNKNOWN_CLIENT


def visitor_network(request: Request) -> str:
    """What every address-based limit counts: one IPv4 address or one IPv6 /64 (SECURITY 9)."""
    return client_network(client_ip(request))


def get_limiter(request: Request) -> RateLimiter:
    limiter: RateLimiter = request.app.state.rate_limiter
    return limiter


def get_rules(request: Request) -> RateRules:
    rules: RateRules = request.app.state.rate_rules
    return rules


async def enforce(limiter: RateLimiter, checks: list[tuple[RateRule, str]], *, route: str) -> None:
    """Count one attempt against every check; raise 429 if any denies (longest wait wins).

    Each rule counts on its own: one that has room counts the attempt even when another denies.
    """
    decisions = [await limiter.hit(rule, identifier) for rule, identifier in checks]
    _refuse(checks, decisions, route)


async def enforce_together(
    limiter: RateLimiter, checks: list[tuple[RateRule, str]], *, route: str
) -> None:
    """Like `enforce`, but a refused attempt is counted by none of the checks."""
    _refuse(checks, await limiter.hit_all(checks), route)


def _refuse(checks: list[tuple[RateRule, str]], decisions: list[RateDecision], route: str) -> None:
    denied = [(rule, d) for (rule, _), d in zip(checks, decisions, strict=True) if not d.allowed]
    if denied:
        retry_after = max(d.retry_after_seconds for _, d in denied)
        for rule, _ in denied:
            metrics.count(RATE_LIMITED, rule=rule.scope)
        security_event(
            "rate_limited",
            scope=",".join(rule.scope for rule, _ in denied),
            retry_after=retry_after,
            route=route,
        )
        raise RateLimitedError(retry_after)


async def search_rate_limit(request: Request) -> None:
    """Dependency for `/search` and `/products?q=`: per client network, fails open. Searches the
    storefront renders on its server arrive with the visitor's address (SECURITY section 9)."""
    if not request.query_params.get("q"):
        return
    rule = get_rules(request).search
    try:
        await enforce(
            get_limiter(request), [(rule, visitor_network(request))], route=request.url.path
        )
    except (RedisConnectionError, RedisTimeoutError):
        logger.warning("Search rate limit skipped: Redis unavailable")  # fail open


SearchRateLimit = Annotated[None, Depends(search_rate_limit)]


async def media_rate_limit(request: Request) -> None:
    """Dependency for `/media/{key}`: per client network, generous, fails open like search."""
    rule = get_rules(request).media
    try:
        await enforce(
            get_limiter(request), [(rule, visitor_network(request))], route="/api/v1/media"
        )
    except (RedisConnectionError, RedisTimeoutError):
        logger.warning("Media rate limit skipped: Redis unavailable")  # fail open
