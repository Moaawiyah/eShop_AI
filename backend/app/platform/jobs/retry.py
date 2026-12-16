"""Retry policy: full-jitter exponential backoff, attempt and duration limits (ADR-0016).

Delay before attempt n+1 is `uniform(0, min(cap, base * 2 ** (n - 1)))`. The random source
and the clock are injected, so tests are deterministic. Error text is redacted and
truncated before it is stored or logged.
"""

from __future__ import annotations

import random
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

Clock = Callable[[], datetime]
Uniform = Callable[[float, float], float]

MAX_ERROR_CHARS = 500
REDACTED = "[REDACTED]"
_SECRET_ASSIGNMENT = re.compile(
    r"(?i)\b(password|passwd|secret|token|api[_-]?key|authorization|cookie|session)\b"
    r"(\s*[=:]\s*)(?:bearer\s+)?\S+"
)
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_LONG_TOKEN = re.compile(r"[A-Za-z0-9_+/=-]{32,}")
_CARD_NUMBER = re.compile(r"\b(?:\d[ -]?){13,19}\b")


def utc_now() -> datetime:
    return datetime.now(UTC)


def redact_error(message: str) -> str:
    """Remove secrets and personal data patterns, then truncate."""
    cleaned = _SECRET_ASSIGNMENT.sub(lambda m: f"{m.group(1)}{m.group(2)}{REDACTED}", message)
    cleaned = _EMAIL.sub("[EMAIL]", cleaned)
    cleaned = _CARD_NUMBER.sub(REDACTED, cleaned)
    cleaned = _LONG_TOKEN.sub(REDACTED, cleaned)
    if len(cleaned) > MAX_ERROR_CHARS:
        return cleaned[: MAX_ERROR_CHARS - 1] + "…"
    return cleaned


def describe_error(error: BaseException) -> str:
    """`ExceptionType: message`, redacted and truncated."""
    return redact_error(f"{type(error).__name__}: {error}")


@dataclass(frozen=True, slots=True)
class RetryPolicy:
    max_attempts: int = 5
    base_seconds: float = 5.0
    cap_seconds: float = 900.0
    max_total_seconds: float = 86_400.0

    def ceiling(self, attempt: int) -> float:
        """Upper bound of the delay after the given (1-based) failed attempt."""
        exponent = min(max(attempt, 1) - 1, 62)
        return float(min(self.cap_seconds, self.base_seconds * 2**exponent))

    def delay(self, attempt: int, uniform: Uniform = random.uniform) -> timedelta:
        """Full-jitter delay; the jitter source is not security relevant."""
        return timedelta(seconds=uniform(0.0, self.ceiling(attempt)))

    def exhausted(self, attempt: int, created_at: datetime, now: datetime) -> bool:
        """True when no further attempt is allowed (count or total duration)."""
        return (
            attempt >= self.max_attempts
            or (now - created_at).total_seconds() >= self.max_total_seconds
        )
