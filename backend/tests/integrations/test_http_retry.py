"""Retry policy math and Retry-After parsing (pure, injected clock/sleep/random)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from app.integrations.errors import PermanentError, RateLimited, Unavailable
from app.integrations.http.retry import RetryPolicy, parse_retry_after, retry_call
from tests.integrations.support import FakeTime

POLICY = RetryPolicy(
    max_attempts=4, base_delay_seconds=1, max_delay_seconds=4, max_total_seconds=10
)

pytestmark = pytest.mark.anyio


def test_backoff_is_full_jitter_and_capped() -> None:
    assert POLICY.backoff(1, lambda: 0.0) == 0.0
    assert POLICY.backoff(1, lambda: 0.999) == pytest.approx(0.999)
    assert POLICY.backoff(2, lambda: 1.0) == 2.0
    assert POLICY.backoff(6, lambda: 1.0) == 4.0  # capped


async def _run(errors: list[Exception], *, idempotent: bool = True, policy: RetryPolicy = POLICY):
    time, calls = FakeTime(), []

    async def op() -> str:
        calls.append(1)
        if errors:
            raise errors.pop(0)
        return "ok"

    try:
        result = await retry_call(
            op, policy, idempotent=idempotent, clock=time.clock, sleep=time.sleep, rng=lambda: 0.5
        )
    except Exception as error:
        return error, len(calls), time
    return result, len(calls), time


async def test_retries_transient_then_succeeds() -> None:
    result, calls, time = await _run([Unavailable("x"), Unavailable("x")])
    assert (result, calls) == ("ok", 3)
    assert time.sleeps == [0.5, 1.0]  # jitter 0.5 * (1, 2)


async def test_attempts_are_bounded() -> None:
    result, calls, _ = await _run([Unavailable("x")] * 10)
    assert isinstance(result, Unavailable)
    assert calls == POLICY.max_attempts


async def test_permanent_error_is_not_retried() -> None:
    result, calls, _ = await _run([PermanentError("x")])
    assert isinstance(result, PermanentError)
    assert calls == 1


async def test_non_idempotent_is_not_retried() -> None:
    result, calls, _ = await _run([Unavailable("x")], idempotent=False)
    assert isinstance(result, Unavailable)
    assert calls == 1


async def test_retry_after_is_honoured_but_bounded() -> None:
    policy = RetryPolicy(max_attempts=3, max_retry_after_seconds=7, max_total_seconds=60)
    result, calls, time = await _run(
        [RateLimited("x", retry_after=3), RateLimited("x", retry_after=500)], policy=policy
    )
    assert (result, calls) == ("ok", 3)
    assert time.sleeps == [3, 7]


async def test_total_duration_bounds_retries() -> None:
    policy = RetryPolicy(max_attempts=5, max_total_seconds=5, max_retry_after_seconds=30)
    result, calls, time = await _run([RateLimited("x", retry_after=20)] * 5, policy=policy)
    assert isinstance(result, RateLimited)
    assert calls == 1
    assert time.sleeps == []


@pytest.mark.parametrize(
    ("value", "expected"),
    [("5", 5.0), (" 120 ", 120.0), ("-1", None), ("soon", None), ("", None), (None, None)],
)
def test_parse_retry_after_seconds(value: str | None, expected: float | None) -> None:
    assert parse_retry_after(value) == expected


def test_parse_retry_after_http_date() -> None:
    now = datetime(2026, 12, 16, 12, 0, 0, tzinfo=UTC)
    assert parse_retry_after("Wed, 16 Dec 2026 12:00:30 GMT", now=now) == 30.0
    assert parse_retry_after("Wed, 16 Dec 2026 11:00:00 GMT", now=now) == 0.0
