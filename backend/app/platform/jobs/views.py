"""Read models returned by the public job API (no ORM objects leave this package)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.platform.jobs.models import JobAttemptRow, JobRow


@dataclass(frozen=True, slots=True)
class JobView:
    id: int
    job_type: str
    payload: dict[str, Any]
    status: str
    attempts: int
    max_attempts: int
    run_at: datetime
    last_error: str | None
    result: dict[str, Any] | None
    actor_id: int | None
    correlation_id: str | None
    idempotency_key: str | None
    retry_of: int | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    dead_lettered_at: datetime | None
    discarded_at: datetime | None

    @property
    def is_dead_lettered(self) -> bool:
        return self.dead_lettered_at is not None and self.discarded_at is None


@dataclass(frozen=True, slots=True)
class AttemptView:
    attempt_number: int
    worker_id: str
    started_at: datetime
    finished_at: datetime | None
    outcome: str
    error: str | None


@dataclass(frozen=True, slots=True)
class JobDetail:
    job: JobView
    attempts: list[AttemptView]


@dataclass(frozen=True, slots=True)
class EnqueueResult:
    job: JobView
    created: bool  # False when an existing job matched the idempotency key


@dataclass(frozen=True, slots=True)
class JobFilters:
    status: str | None = None
    job_type: str | None = None
    dead_lettered: bool | None = None  # True: DLQ view (failed, dead-lettered, not discarded)
    created_from: datetime | None = None  # inclusive
    created_to: datetime | None = None  # exclusive


@dataclass(frozen=True, slots=True)
class JobPage:
    items: list[JobView]
    total: int


def job_view(row: JobRow) -> JobView:
    return JobView(
        id=row.id,
        job_type=row.job_type,
        payload=row.payload,
        status=row.status,
        attempts=row.attempts,
        max_attempts=row.max_attempts,
        run_at=row.run_at,
        last_error=row.last_error,
        result=row.result,
        actor_id=row.actor_id,
        correlation_id=row.correlation_id,
        idempotency_key=row.idempotency_key,
        retry_of=row.retry_of,
        created_at=row.created_at,
        started_at=row.started_at,
        finished_at=row.finished_at,
        dead_lettered_at=row.dead_lettered_at,
        discarded_at=row.discarded_at,
    )


def attempt_view(row: JobAttemptRow) -> AttemptView:
    return AttemptView(
        attempt_number=row.attempt_number,
        worker_id=row.worker_id,
        started_at=row.started_at,
        finished_at=row.finished_at,
        outcome=row.outcome,
        error=row.error,
    )
