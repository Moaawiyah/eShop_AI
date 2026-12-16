"""Job administration under `/api/v1/admin/jobs` (SHOP-056, FR-PLAT-014, AC-024, AC-047).

Reads need `jobs.read`; retry and discard need `jobs.write`, are CSRF-protected by the
`/api/v1` router and are listed in `audit_actions.ADMIN_WRITE_AUDIT_ACTIONS`. Mounted by
`app.api.router`.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Query, Response, status

from app.core.permissions import Permission
from app.database.session import SessionDep
from app.modules.admin.audit_actions import ADMIN_PREFIX
from app.modules.admin.params import utc_range
from app.modules.auth.authorization import Actor, require_permission
from app.modules.imports.jobs_schemas import (
    JobDetailResponse,
    JobListResponse,
    JobResponse,
    JobStatusName,
)
from app.modules.imports.jobs_service import JobAdministration
from app.modules.imports.router import get_service
from app.modules.imports.service import ImportService
from app.platform.jobs import JobFilters, JobQueue

PROBLEMS: dict[int | str, dict[str, Any]] = {
    401: {"description": "Not signed in (problem details)."},
    403: {"description": "Missing permission, or CSRF validation failed (problem details)."},
    404: {"description": "Unknown job (problem details)."},
    409: {"description": "The job is not in a state that allows this (problem details)."},
    422: {"description": "Invalid request (problem details)."},
}
Reader = Annotated[Actor, require_permission(Permission.JOBS_READ)]
Writer = Annotated[Actor, require_permission(Permission.JOBS_WRITE)]
JobId = Annotated[int, Path(ge=1, le=9_223_372_036_854_775_807)]
Page = Annotated[int, Query(ge=1, le=10_000)]
PageSize = Annotated[int, Query(ge=1, le=100)]


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(
    prefix=f"{ADMIN_PREFIX.removeprefix('/api/v1')}/jobs",
    tags=["admin-jobs"],
    dependencies=[Depends(_no_store)],
)


def get_administration(
    session: SessionDep, imports: Annotated[ImportService, Depends(get_service)]
) -> JobAdministration:
    return JobAdministration(session, JobQueue(), imports)


Administration = Annotated[JobAdministration, Depends(get_administration)]


@router.get(
    "",
    operation_id="admin_jobs_list",
    response_model=JobListResponse,
    summary="Job history, newest first (`jobs.read`)",
    responses={code: PROBLEMS[code] for code in (401, 403, 422)},
)
async def list_jobs(
    _: Reader,
    service: Administration,
    job_status: Annotated[JobStatusName | None, Query(alias="status")] = None,
    job_type: Annotated[str | None, Query(max_length=60, pattern=r"^[a-z0-9_.-]+$")] = None,
    created_from: Annotated[
        datetime | None, Query(alias="from", description="Inclusive, UTC (naive = UTC).")
    ] = None,
    created_to: Annotated[
        datetime | None, Query(alias="to", description="Exclusive, UTC (naive = UTC).")
    ] = None,
    page: Page = 1,
    page_size: PageSize = 25,
) -> JobListResponse:
    start, end = utc_range(created_from, created_to)
    filters = JobFilters(status=job_status, job_type=job_type, created_from=start, created_to=end)
    return await service.history(filters, page, page_size)


@router.get(
    "/dead-letter",
    operation_id="admin_jobs_dead_letter",
    response_model=JobListResponse,
    summary="The dead-letter queue: failed jobs that were not discarded (`jobs.read`)",
    responses={code: PROBLEMS[code] for code in (401, 403, 422)},
)
async def dead_letter(
    _: Reader, service: Administration, page: Page = 1, page_size: PageSize = 25
) -> JobListResponse:
    return await service.history(JobFilters(dead_lettered=True), page, page_size)


@router.get(
    "/{job_id}",
    operation_id="admin_jobs_get",
    response_model=JobDetailResponse,
    summary="One job with its attempt history and redacted details (`jobs.read`)",
    responses={code: PROBLEMS[code] for code in (401, 403, 404, 422)},
)
async def get_job(_: Reader, job_id: JobId, service: Administration) -> JobDetailResponse:
    return await service.detail(job_id)


@router.post(
    "/{job_id}/retry",
    operation_id="admin_jobs_retry",
    response_model=JobResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Retry a failed or partially succeeded job as a new linked job (`jobs.write`)",
    responses={code: PROBLEMS[code] for code in (401, 403, 404, 409, 422)},
)
async def retry_job(
    actor: Writer, job_id: JobId, service: Administration, response: Response
) -> JobResponse:
    job, created = await service.retry(actor, job_id)
    if not created:
        response.status_code = status.HTTP_200_OK  # this job was already retried
    return job


@router.post(
    "/{job_id}/discard",
    operation_id="admin_jobs_discard",
    response_model=JobResponse,
    summary="Discard a dead-lettered job; the record is kept (`jobs.write`)",
    responses={code: PROBLEMS[code] for code in (401, 403, 404, 409, 422)},
)
async def discard_job(actor: Writer, job_id: JobId, service: Administration) -> JobResponse:
    return await service.discard(actor, job_id)
