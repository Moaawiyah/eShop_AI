"""Back-office order endpoints (FR-ADM-008). Mounted by `app.modules.admin.router`."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Query

from app.core.permissions import Permission
from app.database.session import SessionDep
from app.modules.admin.orders import OrderAdministration
from app.modules.admin.params import utc_range
from app.modules.auth.authorization import Actor, require_permission
from app.modules.orders.admin_repository import OrderFilter
from app.modules.orders.admin_schemas import (
    AdminOrderDetail,
    AdminOrderListResponse,
    TransitionRequest,
)
from app.modules.orders.admin_service import OrdersAdminService
from app.modules.orders.domain import OrderStatus
from app.modules.orders.schemas import OrderStatusValue

PROBLEMS: dict[int | str, dict[str, Any]] = {
    401: {"description": "Not signed in (problem details)."},
    403: {"description": "Missing permission, or CSRF validation failed (problem details)."},
    404: {"description": "`order_not_found` (problem details)."},
    409: {"description": "`invalid_transition` (problem details)."},
    422: {"description": "Invalid request (problem details)."},
}
OrderNumber = Annotated[str, Path(max_length=40, description="e.g. ES-ABC1234567.")]
Reader = Annotated[Actor, require_permission(Permission.ORDERS_READ)]
Writer = Annotated[Actor, require_permission(Permission.ORDERS_WRITE)]

router = APIRouter(prefix="/orders")


def get_reader(session: SessionDep) -> OrdersAdminService:
    return OrdersAdminService(session)


def get_administration(session: SessionDep) -> OrderAdministration:
    return OrderAdministration(session)


@router.get(
    "",
    operation_id="admin_orders_list",
    summary="Search orders, newest first; customer email and name masked "
    "(permission `orders.read`)",
    response_model=AdminOrderListResponse,
    responses={code: PROBLEMS[code] for code in (401, 403, 422)},
)
async def list_orders(
    _: Reader,
    service: Annotated[OrdersAdminService, Depends(get_reader)],
    q: Annotated[
        str | None,
        Query(
            max_length=254,
            description="Order number (exact or prefix, 3 to 13 characters) or exact email.",
        ),
    ] = None,
    status: Annotated[OrderStatusValue | None, Query()] = None,
    created_from: Annotated[
        datetime | None, Query(alias="from", description="Inclusive, UTC (naive = UTC).")
    ] = None,
    created_to: Annotated[
        datetime | None, Query(alias="to", description="Exclusive, UTC (naive = UTC).")
    ] = None,
    page: Annotated[int, Query(ge=1, le=10_000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
) -> AdminOrderListResponse:
    start, end = utc_range(created_from, created_to)
    flt = OrderFilter(status=status, created_from=start, created_to=end)
    return await service.search(q, flt, page, page_size)


@router.get(
    "/{order_number}",
    operation_id="admin_orders_get",
    summary="Order detail with payments, timeline and tracking; account email and name masked "
    "(permission `orders.read`)",
    response_model=AdminOrderDetail,
    responses={code: PROBLEMS[code] for code in (401, 403, 404, 422)},
)
async def get_order(
    _: Reader,
    order_number: OrderNumber,
    service: Annotated[OrdersAdminService, Depends(get_reader)],
) -> AdminOrderDetail:
    return await service.detail(order_number)


@router.post(
    "/{order_number}/transitions",
    operation_id="admin_orders_transition",
    summary="Move an order to processing, shipped, delivered or cancelled "
    "(permission `orders.write`)",
    response_model=AdminOrderDetail,
    responses={code: PROBLEMS[code] for code in (401, 403, 404, 409, 422)},
)
async def transition_order(
    actor: Writer,
    order_number: OrderNumber,
    body: TransitionRequest,
    service: Annotated[OrderAdministration, Depends(get_administration)],
) -> AdminOrderDetail:
    return await service.transition(actor, order_number, OrderStatus(body.status), body.note)
