"""Duplicate review and record retry endpoints (SHOP-061, FR-IMP-009, FR-IMP-017).

`GET .../duplicates` needs `imports.read`; the decision and `POST .../retry-records` need
`imports.write` and are listed in `audit_actions.ADMIN_WRITE_AUDIT_ACTIONS`. Mounted by
`app.api.router`; CSRF and Origin checks come from there.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Query, Response, status

from app.core.permissions import Permission
from app.database.session import SessionDep
from app.modules.admin.audit_actions import ADMIN_PREFIX
from app.modules.auth.authorization import Actor, require_permission
from app.modules.imports.presenters import import_response
from app.modules.imports.review import DuplicateReview
from app.modules.imports.review_schemas import (
    CandidateStatus,
    DuplicateCandidateResponse,
    DuplicateDecision,
    DuplicateListResponse,
    RetryRecordsResponse,
)
from app.modules.imports.router import ImportId, Page, _no_store
from app.platform.jobs import JobQueue

PROBLEMS: dict[int | str, dict[str, Any]] = {
    401: {"description": "Not signed in (problem details)."},
    403: {"description": "Missing permission, or CSRF validation failed (problem details)."},
    404: {"description": "Unknown import or candidate (problem details)."},
    409: {"description": "Not finished, nothing to retry or decision final (problem details)."},
    422: {"description": "Invalid request (problem details)."},
}
Reader = Annotated[Actor, require_permission(Permission.IMPORTS_READ)]
Writer = Annotated[Actor, require_permission(Permission.IMPORTS_WRITE)]
CandidateId = Annotated[int, Path(ge=1, le=9_223_372_036_854_775_807)]

router = APIRouter(
    prefix=f"{ADMIN_PREFIX.removeprefix('/api/v1')}/imports",
    tags=["admin-imports"],
    dependencies=[Depends(_no_store)],
)


def get_review(session: SessionDep) -> DuplicateReview:
    return DuplicateReview(session, JobQueue())


Review = Annotated[DuplicateReview, Depends(get_review)]


@router.get(
    "/{import_id}/duplicates",
    operation_id="admin_imports_duplicates",
    response_model=DuplicateListResponse,
    summary="Probable duplicates held for review (`imports.read`)",
    responses={code: PROBLEMS[code] for code in (401, 403, 404, 422)},
)
async def list_duplicates(
    _: Reader,
    import_id: ImportId,
    review: Review,
    candidate_status: Annotated[CandidateStatus | None, Query(alias="status")] = None,
    page: Page = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
) -> DuplicateListResponse:
    return await review.candidates(import_id, candidate_status, page, page_size)


@router.post(
    "/{import_id}/duplicates/{candidate_id}/decision",
    operation_id="admin_imports_duplicate_decide",
    response_model=DuplicateCandidateResponse,
    summary="Decide a probable duplicate: confirmed or not a duplicate (`imports.write`)",
    responses={code: PROBLEMS[code] for code in (401, 403, 404, 409, 422)},
)
async def decide_duplicate(
    actor: Writer,
    import_id: ImportId,
    candidate_id: CandidateId,
    payload: DuplicateDecision,
    review: Review,
) -> DuplicateCandidateResponse:
    return await review.decide(actor, import_id, candidate_id, payload.decision)


@router.post(
    "/{import_id}/retry-records",
    operation_id="admin_imports_retry_records",
    response_model=RetryRecordsResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Retry only the failed and released records as a new linked job (`imports.write`)",
    responses={code: PROBLEMS[code] for code in (401, 403, 404, 409, 422)},
)
async def retry_records(
    actor: Writer, import_id: ImportId, review: Review, response: Response
) -> RetryRecordsResponse:
    job, created = await review.retry_records(actor, import_id)
    if not created:
        response.status_code = status.HTTP_200_OK  # this retry already exists
    return RetryRecordsResponse(retry=import_response(job), created=created)
