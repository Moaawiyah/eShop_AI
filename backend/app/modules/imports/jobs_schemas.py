"""Job administration API models (SHOP-056, FR-PLAT-014, FR-IMP-015, 016).

Payloads, results and errors are shown redacted: secret-looking keys are replaced and error
texts are scrubbed again on output. All text is plain; the UI renders it as text.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

JobStatusName = Literal[
    "queued", "running", "succeeded", "partially_succeeded", "failed", "cancelled"
]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class JobPagination(Model):
    page: int
    page_size: int
    total_items: int
    total_pages: int


class JobResponse(Model):
    id: int
    job_type: str
    status: JobStatusName
    attempts: int
    max_attempts: int
    run_at: datetime
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    dead_lettered_at: datetime | None
    discarded_at: datetime | None
    retry_of: int | None = Field(description="The job this one is a retry of, if any.")
    last_error: str | None = Field(description="Redacted, plain text.")
    in_dead_letter_queue: bool = Field(description="Dead-lettered and not discarded.")


class JobAttemptResponse(Model):
    attempt_number: int
    worker_id: str
    outcome: str
    started_at: datetime
    finished_at: datetime | None
    error: str | None = Field(description="Redacted, plain text.")


class JobDetailResponse(JobResponse):
    actor_id: int | None
    correlation_id: str | None
    payload: dict[str, Any] = Field(description="Redacted; references records by ID.")
    result: dict[str, Any] | None = Field(description="Redacted summary of a finished run.")
    attempt_history: list[JobAttemptResponse]
    retried_by: list[int] = Field(description="Jobs created by retrying this one, oldest first.")
    import_id: int | None = Field(description="The import this job runs (import jobs only).")
    can_retry: bool
    can_discard: bool


class JobListResponse(Model):
    items: list[JobResponse]
    pagination: JobPagination
