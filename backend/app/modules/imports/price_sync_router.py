"""Price synchronization endpoints under `/api/v1/admin/price-sync` (SHOP-059, AW-04).

Reads need `imports.read`; approve, reject and run-now need `imports.write` (Administrator and
Catalog Manager) and each records exactly one audit entry (`ADMIN_WRITE_AUDIT_ACTIONS`).
Prices are simulated and labelled so. CSRF and Origin checks come from `app.api.router`.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Query, Request, Response, status

from app.core.permissions import Permission
from app.core.settings import Settings
from app.database.session import SessionDep
from app.modules.admin.audit_actions import ADMIN_PREFIX
from app.modules.auth.authorization import Actor, require_permission
from app.modules.imports.price_approval import PriceApprovalService
from app.modules.imports.price_reading import PriceSyncReader, run_response
from app.modules.imports.price_schemas import (
    ApprovalStatus,
    PriceApprovalListResponse,
    PriceApprovalResponse,
    PriceSyncRequestResponse,
    PriceSyncRunListResponse,
)
from app.platform.jobs import JobQueue, RetryPolicy

PROBLEMS: dict[int | str, dict[str, Any]] = {
    401: {"description": "Not signed in (problem details)."},
    403: {"description": "Missing permission, or CSRF validation failed (problem details)."},
    404: {"description": "Unknown approval (problem details)."},
    409: {"description": "Decided differently, or the price changed (problem details)."},
    422: {"description": "Invalid request (problem details)."},
}
Reader = Annotated[Actor, require_permission(Permission.IMPORTS_READ)]
Writer = Annotated[Actor, require_permission(Permission.IMPORTS_WRITE)]
ApprovalId = Annotated[int, Path(ge=1, le=9_223_372_036_854_775_807)]


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(
    prefix=f"{ADMIN_PREFIX.removeprefix('/api/v1')}/price-sync",
    tags=["admin-price-sync"],
    dependencies=[Depends(_no_store)],
)


def _settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def get_service(request: Request, session: SessionDep) -> PriceApprovalService:
    settings = _settings(request)
    queue = JobQueue(RetryPolicy(max_attempts=settings.job_max_attempts))
    return PriceApprovalService(session, queue, settings.price_sync_manual_window_seconds)


Service = Annotated[PriceApprovalService, Depends(get_service)]


@router.get(
    "/runs",
    operation_id="admin_price_sync_runs",
    response_model=PriceSyncRunListResponse,
    summary="Latest price sync runs and the pending count (`imports.read`)",
    responses={code: PROBLEMS[code] for code in (401, 403, 422)},
)
async def latest_runs(
    _: Reader,
    request: Request,
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=50)] = 10,
) -> PriceSyncRunListResponse:
    reader = PriceSyncReader(session)
    settings = _settings(request)
    return PriceSyncRunListResponse(
        items=[run_response(r) for r in await reader.latest_runs(limit)],
        pending_approvals=await reader.pending_count(),
        threshold_percent=settings.price_sync_threshold_percent,
        schedule_enabled=settings.schedule_price_sync_enabled,
    )


@router.post(
    "/runs",
    operation_id="admin_price_sync_run_now",
    response_model=PriceSyncRequestResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Run the price sync now; requests in one window share one run (`imports.write`)",
    responses={code: PROBLEMS[code] for code in (401, 403)},
)
async def run_now(actor: Writer, service: Service) -> PriceSyncRequestResponse:
    job_id, slot, created = await service.run_now(actor)
    return PriceSyncRequestResponse(job_id=job_id, slot_start=slot, already_requested=not created)


@router.get(
    "/approvals",
    operation_id="admin_price_sync_approvals",
    response_model=PriceApprovalListResponse,
    summary="Price changes held for approval, newest first (`imports.read`)",
    responses={code: PROBLEMS[code] for code in (401, 403, 422)},
)
async def list_approvals(
    _: Reader,
    session: SessionDep,
    approval_status: Annotated[ApprovalStatus | None, Query(alias="status")] = None,
    product_id: Annotated[int | None, Query(ge=1, le=9_223_372_036_854_775_807)] = None,
    page: Annotated[int, Query(ge=1, le=10_000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
) -> PriceApprovalListResponse:
    return await PriceSyncReader(session).approvals(approval_status, product_id, page, page_size)


@router.post(
    "/approvals/{approval_id}/approve",
    operation_id="admin_price_sync_approve",
    response_model=PriceApprovalResponse,
    summary="Approve a held change: applies the price once (`imports.write`)",
    responses={code: PROBLEMS[code] for code in (401, 403, 404, 409, 422)},
)
async def approve(
    actor: Writer, approval_id: ApprovalId, service: Service, session: SessionDep
) -> PriceApprovalResponse:
    row = await service.approve(actor, approval_id)
    return (await PriceSyncReader(session).present([row]))[0]


@router.post(
    "/approvals/{approval_id}/reject",
    operation_id="admin_price_sync_reject",
    response_model=PriceApprovalResponse,
    summary="Reject a held change: the price stays (`imports.write`)",
    responses={code: PROBLEMS[code] for code in (401, 403, 404, 409, 422)},
)
async def reject(
    actor: Writer, approval_id: ApprovalId, service: Service, session: SessionDep
) -> PriceApprovalResponse:
    row = await service.reject(actor, approval_id)
    return (await PriceSyncReader(session).present([row]))[0]
