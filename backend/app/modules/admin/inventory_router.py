"""Back-office inventory endpoints under `/api/v1/admin/inventory` (SHOP-043, FR-ADM-006/007).

Reads need `inventory.read`, writes `inventory.write`; each write is audited in its transaction
(`audit_actions.ADMIN_WRITE_AUDIT_ACTIONS`). Exact quantities appear here only.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Query, Response

from app.core.permissions import Permission
from app.database.session import SessionDep
from app.modules.admin.errors import InvalidTimeRangeError
from app.modules.admin.inventory_admin import ATTENTION, InventoryAdministration
from app.modules.admin.inventory_schemas import (
    AdjustmentRequest,
    AdjustmentResponse,
    MovementListResponse,
    StockItemResponse,
    StockListResponse,
    ThresholdRequest,
)
from app.modules.auth.authorization import Actor, require_permission
from app.modules.inventory import Availability, MovementFilter

PROBLEMS: dict[int | str, dict[str, Any]] = {
    401: {"description": "Not signed in (problem details)."},
    403: {"description": "Missing permission, or CSRF validation failed (problem details)."},
    404: {"description": "Unknown product (`target_not_found`)."},
    409: {"description": "`stock_would_be_negative` or `stock_limit_exceeded`."},
    422: {"description": "Invalid request, e.g. `invalid_adjustment` (problem details)."},
}
Reader = Annotated[Actor, require_permission(Permission.INVENTORY_READ)]
Writer = Annotated[Actor, require_permission(Permission.INVENTORY_WRITE)]
BigId = 9_223_372_036_854_775_807
ProductId = Annotated[int, Path(ge=1, le=BigId)]


class StockFilter(StrEnum):
    IN_STOCK = "in_stock"
    LOW_STOCK = "low_stock"
    OUT_OF_STOCK = "out_of_stock"
    ATTENTION = "attention"  # low stock or out of stock


class MovementReason(StrEnum):
    """Movement kind (`sale`, `cancellation`, `adjustment`) or an adjustment reason code."""

    SALE = "sale"
    CANCELLATION = "cancellation"
    ADJUSTMENT = "adjustment"
    RECEIVED = "received"
    RETURNED = "returned"
    DAMAGED = "damaged"
    LOST = "lost"
    CORRECTION = "correction"


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(prefix="/admin/inventory", tags=["admin"], dependencies=[Depends(_no_store)])


def get_administration(session: SessionDep) -> InventoryAdministration:
    return InventoryAdministration(session)


Service = Annotated[InventoryAdministration, Depends(get_administration)]
Page = Annotated[int, Query(ge=1, le=10_000)]
PageSize = Annotated[int, Query(ge=1, le=100)]
From = Annotated[datetime | None, Query(alias="from", description="Inclusive, UTC (naive = UTC).")]
To = Annotated[datetime | None, Query(alias="to", description="Exclusive, UTC (naive = UTC).")]


def _utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _filter(
    product_id: int | None,
    reason: MovementReason | None,
    start: datetime | None,
    end: datetime | None,
) -> MovementFilter:
    created_from, created_to = _utc(start), _utc(end)
    if created_from is not None and created_to is not None and created_from > created_to:
        raise InvalidTimeRangeError
    return MovementFilter(product_id, reason.value if reason else None, created_from, created_to)


@router.get(
    "",
    operation_id="admin_inventory_list",
    summary="Stock levels with search and status filter (permission `inventory.read`)",
    response_model=StockListResponse,
    responses={code: PROBLEMS[code] for code in (401, 403, 422)},
)
async def list_stock(
    _: Reader,
    service: Service,
    q: Annotated[
        str | None, Query(min_length=1, max_length=100, description="Name or SKU.")
    ] = None,
    status: StockFilter | None = None,
    page: Page = 1,
    page_size: PageSize = 25,
) -> StockListResponse:
    statuses: tuple[Availability, ...] | None = None
    if status is StockFilter.ATTENTION:
        statuses = ATTENTION
    elif status is not None:
        statuses = (Availability(status.value),)
    return await service.overview(search=q, statuses=statuses, page=page, page_size=page_size)


@router.get(
    "/movements",
    operation_id="admin_inventory_movements",
    summary="Movement history of all products, newest first (permission `inventory.read`)",
    response_model=MovementListResponse,
    responses={code: PROBLEMS[code] for code in (401, 403, 422)},
)
async def list_movements(
    _: Reader,
    service: Service,
    product_id: Annotated[int | None, Query(ge=1, le=BigId)] = None,
    reason: MovementReason | None = None,
    occurred_from: From = None,
    occurred_to: To = None,
    page: Page = 1,
    page_size: PageSize = 25,
) -> MovementListResponse:
    filters = _filter(product_id, reason, occurred_from, occurred_to)
    return await service.movements(filters, page, page_size)


@router.get(
    "/{product_id}/movements",
    operation_id="admin_inventory_product_movements",
    summary="Movement history of one product, newest first (permission `inventory.read`)",
    response_model=MovementListResponse,
    responses={code: PROBLEMS[code] for code in (401, 403, 422)},
)
async def product_movements(
    _: Reader,
    product_id: ProductId,
    service: Service,
    reason: MovementReason | None = None,
    occurred_from: From = None,
    occurred_to: To = None,
    page: Page = 1,
    page_size: PageSize = 25,
) -> MovementListResponse:
    filters = _filter(product_id, reason, occurred_from, occurred_to)
    return await service.movements(filters, page, page_size)


@router.post(
    "/{product_id}/adjustments",
    operation_id="admin_inventory_adjust",
    summary="Adjust stock by a signed delta with a mandatory reason (permission `inventory.write`)",
    response_model=AdjustmentResponse,
    status_code=201,
    responses={code: PROBLEMS[code] for code in (401, 403, 404, 409, 422)},
)
async def adjust_stock(
    actor: Writer, product_id: ProductId, body: AdjustmentRequest, service: Service
) -> AdjustmentResponse:
    return await service.adjust(actor, product_id, body)


@router.put(
    "/{product_id}/low-stock-threshold",
    operation_id="admin_inventory_set_threshold",
    summary="Set the low-stock threshold (permission `inventory.write`)",
    response_model=StockItemResponse,
    responses={code: PROBLEMS[code] for code in (401, 403, 404, 422)},
)
async def set_threshold(
    actor: Writer, product_id: ProductId, body: ThresholdRequest, service: Service
) -> StockItemResponse:
    return await service.set_threshold(actor, product_id, body.low_stock_threshold)
