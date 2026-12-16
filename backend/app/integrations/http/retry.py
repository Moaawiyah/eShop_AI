"""Bounded retry with exponential back-off and full jitter (ARCHITECTURE 4.2, FR-PLAT-009).

Pure and clock-injectable: tests pass fake `clock`, `sleep` and `rng`. Only
`TransientError`s of idempotent operations are retried; `Retry-After` is honoured but
capped, and the whole sequence stops at `max_total_seconds`.
"""

from __future__ import annotations

import email.utils
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from app.integrations.errors import TransientError

Clock = Callable[[], float]
Sleep = Callable[[float], Awaitable[None]]
Random = Callable[[], float]  # uniform in [0, 1)
IDEMPOTENT_METHODS = frozenset({"GET", "HEAD", "OPTIONS", "PUT", "DELETE"})


@dataclass(frozen=True, slots=True)
class RetryPolicy:
    max_attempts: int = 3
    base_delay_seconds: float = 0.25
    max_delay_seconds: float = 5.0
    max_total_seconds: float = 20.0
    max_retry_after_seconds: float = 30.0

    def backoff(self, attempt: int, rng: Random) -> float:
        """Full jitter: uniform in [0, min(cap, base * 2^(attempt-1))]."""
        ceiling = min(self.max_delay_seconds, self.base_delay_seconds * 2 ** (attempt - 1))
        return float(rng() * ceiling)


def parse_retry_after(value: str | None, *, now: datetime | None = None) -> float | None:
    """Parse delta-seconds or an HTTP date; invalid or negative values give None."""
    if not value:
        return None
    value = value.strip()
    if value.isdigit():
        return float(value)
    try:
        when = email.utils.parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    return max(0.0, (when - (now or datetime.now(UTC))).total_seconds())


async def retry_call[T](
    operation: Callable[[], Awaitable[T]],
    policy: RetryPolicy,
    *,
    idempotent: bool,
    clock: Clock,
    sleep: Sleep,
    rng: Random,
) -> T:
    """Run `operation`, retrying transient failures while attempts and time remain."""
    started = clock()
    attempt = 1
    while True:
        try:
            return await operation()
        except TransientError as error:
            if not idempotent or attempt >= policy.max_attempts:
                raise
            delay = policy.backoff(attempt, rng)
            if error.retry_after is not None:
                delay = max(delay, min(error.retry_after, policy.max_retry_after_seconds))
            if clock() - started + delay > policy.max_total_seconds:
                raise
            await sleep(delay)
            attempt += 1
