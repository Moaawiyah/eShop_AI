"""Job read models to API models: redacts payloads, results and errors (SHOP-056)."""

from __future__ import annotations

from math import ceil
from typing import Any

from app.core.redaction import redact
from app.modules.imports.jobs_schemas import (
    JobAttemptResponse,
    JobDetailResponse,
    JobPagination,
    JobResponse,
)
from app.platform.jobs import AttemptView, JobStatus, JobView, redact_error

RETRYABLE = frozenset({JobStatus.FAILED, JobStatus.PARTIALLY_SUCCEEDED})


def pagination(page: int, page_size: int, total: int) -> JobPagination:
    return JobPagination(
        page=page, page_size=page_size, total_items=total, total_pages=ceil(total / page_size)
    )


def _error(text: str | None) -> str | None:
    return None if text is None else redact_error(text)


def can_retry(job: JobView) -> bool:
    return job.status in RETRYABLE and job.discarded_at is None


def job_response(job: JobView) -> JobResponse:
    return JobResponse(
        id=job.id,
        job_type=job.job_type,
        status=job.status,  # type: ignore[arg-type]
        attempts=job.attempts,
        max_attempts=job.max_attempts,
        run_at=job.run_at,
        created_at=job.created_at,
        started_at=job.started_at,
        finished_at=job.finished_at,
        dead_lettered_at=job.dead_lettered_at,
        discarded_at=job.discarded_at,
        retry_of=job.retry_of,
        last_error=_error(job.last_error),
        in_dead_letter_queue=job.is_dead_lettered,
    )


def attempt_response(attempt: AttemptView) -> JobAttemptResponse:
    return JobAttemptResponse(
        attempt_number=attempt.attempt_number,
        worker_id=attempt.worker_id,
        outcome=attempt.outcome,
        started_at=attempt.started_at,
        finished_at=attempt.finished_at,
        error=_error(attempt.error),
    )


def job_detail_response(
    job: JobView, attempts: list[AttemptView], retried_by: list[int], import_id: int | None
) -> JobDetailResponse:
    result: dict[str, Any] | None = None if job.result is None else redact(job.result)
    return JobDetailResponse(
        **job_response(job).model_dump(),
        actor_id=job.actor_id,
        correlation_id=job.correlation_id,
        payload=redact(job.payload),
        result=result,
        attempt_history=[attempt_response(a) for a in attempts],
        retried_by=retried_by,
        import_id=import_id,
        can_retry=can_retry(job),
        can_discard=job.is_dead_lettered,
    )
