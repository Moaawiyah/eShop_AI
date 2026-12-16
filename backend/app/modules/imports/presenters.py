"""ORM rows and results to API models (SHOP-055). Text fields are plain strings, bounded."""

from __future__ import annotations

from math import ceil

from app.modules.imports.dry_run import DryRunResult
from app.modules.imports.issues import RowIssue
from app.modules.imports.models import ImportFile, ImportJob, ImportJobError
from app.modules.imports.schemas import (
    DryRunResponse,
    DryRunSummary,
    ImportCounts,
    ImportErrorResponse,
    ImportPagination,
    ImportResponse,
    ProbableDuplicateResponse,
    RowIssueResponse,
)

MAX_REASON = 300


def pagination(page: int, page_size: int, total: int) -> ImportPagination:
    return ImportPagination(
        page=page, page_size=page_size, total_items=total, total_pages=ceil(total / page_size)
    )


def import_response(job: ImportJob, status: str | None = None) -> ImportResponse:
    """`status` overrides the mirrored column with the queue's authoritative value."""
    return ImportResponse(
        id=job.id,
        job_id=job.job_id,
        status=status or job.status,  # type: ignore[arg-type]
        source=job.source,
        filename=job.filename,
        sha256=job.sha256,
        requested_by=job.requested_by,
        total_rows=job.total_rows,
        counts=ImportCounts(
            created=job.created_count,
            updated=job.updated_count,
            skipped=job.skipped_count,
            failed=job.failed_count,
        ),
        retry_of=job.retry_of,
        created_at=job.created_at,
        started_at=job.started_at,
        finished_at=job.finished_at,
    )


def issue_response(issue: RowIssue) -> RowIssueResponse:
    return RowIssueResponse(
        row=issue.row_number,
        kind=issue.kind.value,
        field=issue.field,
        reason=issue.reason[:MAX_REASON],
    )


def error_response(error: ImportJobError) -> ImportErrorResponse:
    return ImportErrorResponse(
        id=error.id,
        row=error.row_number,
        kind=error.kind,  # type: ignore[arg-type]
        field=error.field,
        reason=error.reason[:MAX_REASON],
    )


def dry_run_response(file: ImportFile, result: DryRunResult, limit: int) -> DryRunResponse:
    return DryRunResponse(
        upload_id=file.id,
        filename=file.filename,
        file_format=file.file_format,  # type: ignore[arg-type]
        source=file.source,
        sha256=file.sha256,
        summary=DryRunSummary(
            total_rows=result.total_rows,
            valid_rows=result.valid_rows,
            would_create=result.would_create,
            would_update=result.would_update,
            would_skip=result.would_skip,
            duplicate_rows=result.duplicate_rows,
            invalid_rows=result.invalid_rows,
            probable_duplicate_rows=len(result.probable_duplicates),
        ),
        probable_duplicates=[
            ProbableDuplicateResponse(
                row=p.row_number,
                name=p.name[:MAX_REASON],
                candidate_sku=p.candidate_sku,
                candidate_name=p.candidate_name[:MAX_REASON],
                score=p.score,
            )
            for p in result.probable_duplicates[:limit]
        ],
        issues=[issue_response(i) for i in result.issues[:limit]],
        issues_truncated=len(result.issues) > limit,
        unknown_columns=[c[:100] for c in result.unknown_columns[:50]],
    )
