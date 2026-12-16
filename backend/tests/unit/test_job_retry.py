"""Retry math, error redaction and the state machine (ADR-0016)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.platform.jobs import InvalidJobStateError, JobStatus, RetryPolicy, redact_error
from app.platform.jobs.retry import MAX_ERROR_CHARS
from app.platform.jobs.states import TERMINAL, TRANSITIONS, ensure_transition

POLICY = RetryPolicy(max_attempts=5, base_seconds=5, cap_seconds=60, max_total_seconds=3600)
T0 = datetime(2026, 12, 16, tzinfo=UTC)


@pytest.mark.parametrize(
    ("attempt", "ceiling"), [(1, 5), (2, 10), (3, 20), (4, 40), (5, 60), (6, 60), (200, 60)]
)
def test_backoff_ceiling_doubles_up_to_the_cap(attempt: int, ceiling: float) -> None:
    assert POLICY.ceiling(attempt) == ceiling


def test_delay_is_full_jitter_between_zero_and_the_ceiling() -> None:
    seen: list[tuple[float, float]] = []

    def uniform(low: float, high: float) -> float:
        seen.append((low, high))
        return high / 2

    assert POLICY.delay(3, uniform) == timedelta(seconds=10)
    assert seen == [(0.0, 20.0)]
    assert POLICY.delay(1, lambda low, _: low) == timedelta(0)


def test_attempts_are_bounded() -> None:
    assert not POLICY.exhausted(4, T0, T0)
    assert POLICY.exhausted(5, T0, T0)


def test_total_duration_is_bounded() -> None:
    assert not POLICY.exhausted(1, T0, T0 + timedelta(seconds=3599))
    assert POLICY.exhausted(1, T0, T0 + timedelta(seconds=3600))


def test_error_text_is_redacted_and_truncated() -> None:
    message = (
        "failed for jane.doe@example.com password=hunter2 token: abc "
        "card 4111 1111 1111 1111 key " + "A" * 40
    )
    cleaned = redact_error(message)
    for leaked in ("jane.doe", "hunter2", "4111", "A" * 32, "abc"):
        assert leaked not in cleaned
    assert len(redact_error("x " * 1000)) <= MAX_ERROR_CHARS


def test_state_machine_allows_only_declared_transitions() -> None:
    ensure_transition(JobStatus.QUEUED, JobStatus.RUNNING)
    ensure_transition(JobStatus.RUNNING, JobStatus.QUEUED)  # retry or lease reclaim
    ensure_transition(JobStatus.RUNNING, JobStatus.PARTIALLY_SUCCEEDED)
    for old, new in [
        (JobStatus.QUEUED, JobStatus.SUCCEEDED),
        (JobStatus.SUCCEEDED, JobStatus.QUEUED),
        (JobStatus.FAILED, JobStatus.RUNNING),
        (JobStatus.CANCELLED, JobStatus.QUEUED),
        (JobStatus.RUNNING, JobStatus.CANCELLED),
    ]:
        with pytest.raises(InvalidJobStateError):
            ensure_transition(old, new)


def test_terminal_states_have_no_exits() -> None:
    assert {
        JobStatus.SUCCEEDED,
        JobStatus.PARTIALLY_SUCCEEDED,
        JobStatus.FAILED,
        JobStatus.CANCELLED,
    } == TERMINAL
    assert all(not TRANSITIONS[status] for status in TERMINAL)
