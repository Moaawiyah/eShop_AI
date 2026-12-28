"""Metrics and the span of one job execution (SHOP-088)."""

from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from app.core.telemetry import metrics, tracing
from app.core.telemetry.catalog import JOB_DURATION, JOBS_FINISHED
from app.platform.jobs.repository import ClaimedJob


@dataclass(slots=True)
class Execution:
    outcome: str = "unrecorded"  # until the database has taken the result


@contextmanager
def observed(job: ClaimedJob) -> Iterator[Execution]:
    """Around the whole execution. The trace continues that of the request, if it was traced."""
    execution = Execution()
    started = time.perf_counter()
    with tracing.root(
        f"job {job.job_type}",
        parent=job.trace_context,
        job_type=job.job_type,
        attempt=job.attempt,
        correlation_id=job.correlation_id,
    ) as span:
        try:
            yield execution
        finally:
            metrics.count(JOBS_FINISHED, job_type=job.job_type, outcome=execution.outcome)
            metrics.observe(JOB_DURATION, time.perf_counter() - started, job_type=job.job_type)
            span.set(outcome=execution.outcome)
            if execution.outcome in ("failed", "retried", "unrecorded"):
                span.fail(execution.outcome)
