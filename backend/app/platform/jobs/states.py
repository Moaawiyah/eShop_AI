"""Job states and the allowed transitions (ADR-0016, FR-IMP-014).

A dead-lettered job is `failed` with `dead_lettered_at` set; a discarded one additionally
has `discarded_at`. Lease-expiry reclaim moves `running` back to `queued`.
"""

from __future__ import annotations

from enum import StrEnum

from app.platform.jobs.errors import InvalidJobStateError


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    PARTIALLY_SUCCEEDED = "partially_succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class AttemptOutcome(StrEnum):
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    PARTIALLY_SUCCEEDED = "partially_succeeded"
    TRANSIENT_ERROR = "transient_error"
    PERMANENT_ERROR = "permanent_error"
    LEASE_EXPIRED = "lease_expired"


TRANSITIONS: dict[JobStatus, frozenset[JobStatus]] = {
    JobStatus.QUEUED: frozenset({JobStatus.RUNNING, JobStatus.CANCELLED}),
    JobStatus.RUNNING: frozenset(
        {
            JobStatus.SUCCEEDED,
            JobStatus.PARTIALLY_SUCCEEDED,
            JobStatus.FAILED,
            JobStatus.QUEUED,  # transient failure with retries left, or an expired lease
        }
    ),
    JobStatus.SUCCEEDED: frozenset(),
    JobStatus.PARTIALLY_SUCCEEDED: frozenset(),
    JobStatus.FAILED: frozenset(),
    JobStatus.CANCELLED: frozenset(),
}
TERMINAL = frozenset(status for status, targets in TRANSITIONS.items() if not targets)


def ensure_transition(old: JobStatus, new: JobStatus) -> None:
    if new not in TRANSITIONS[old]:
        raise InvalidJobStateError(f"cannot move a job from {old} to {new}")
