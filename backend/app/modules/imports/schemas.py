"""Import API request and response models (strict; documented in `docs/import-format.md`)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ImportStatus = Literal[
    "queued", "running", "succeeded", "partially_succeeded", "failed", "cancelled"
]
IssueKindName = Literal["invalid", "duplicate", "conflict"]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ImportPagination(Model):
    page: int
    page_size: int
    total_items: int
    total_pages: int


class RowIssueResponse(Model):
    row: int = Field(
        description="Spreadsheet row (CSV, header = 1) or array index (JSON); 0 = file."
    )
    kind: IssueKindName
    field: str | None
    reason: str = Field(description="Plain text naming the field and the rule; render as text.")


class DryRunSummary(Model):
    total_rows: int
    valid_rows: int = Field(description="Rows that passed validation and are not file repeats.")
    would_create: int
    would_update: int
    would_skip: int = Field(description="Valid rows identical to the catalog (no change).")
    duplicate_rows: int = Field(description="Repeats within the file or of existing products.")
    invalid_rows: int
    probable_duplicate_rows: int = Field(
        description="New rows held for review at import time: a similar title exists (FR-IMP-009)."
    )


class ProbableDuplicateResponse(Model):
    row: int
    name: str
    candidate_sku: str
    candidate_name: str
    score: float = Field(description="Title similarity, 0 to 1.")


class DryRunResponse(Model):
    upload_id: int = Field(description="Pass to the confirm call; expires if unconfirmed.")
    filename: str
    file_format: Literal["csv", "json"]
    source: str
    sha256: str
    summary: DryRunSummary
    issues: list[RowIssueResponse]
    probable_duplicates: list[ProbableDuplicateResponse] = Field(
        description="Rows an import would hold for review; listed up to the report limit."
    )
    issues_truncated: bool = Field(description="True when more issues exist than were listed.")
    unknown_columns: list[str] = Field(description="Columns that are ignored.")


class ImportConfirm(Model):
    upload_id: int = Field(ge=1, le=9_223_372_036_854_775_807)


class ImportCounts(Model):
    created: int
    updated: int
    skipped: int
    failed: int


class ImportResponse(Model):
    id: int
    job_id: int
    status: ImportStatus
    source: str
    filename: str
    sha256: str
    requested_by: int
    total_rows: int | None
    counts: ImportCounts
    retry_of: int | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class AttemptResponse(Model):
    attempt_number: int
    outcome: str
    started_at: datetime
    finished_at: datetime | None
    error: str | None


class ImportDetailResponse(ImportResponse):
    attempts: list[AttemptResponse]
    max_attempts: int
    last_error: str | None
    retried_by: list[int] = Field(description="Imports created by retrying this one.")
    can_retry: bool


class ImportListResponse(Model):
    items: list[ImportResponse]
    pagination: ImportPagination


class ImportErrorResponse(RowIssueResponse):
    id: int


class ImportErrorListResponse(Model):
    items: list[ImportErrorResponse]
    pagination: ImportPagination
