"""Order endpoints under `/api/v1/orders` (FR-CHK, FR-PAY, FR-ORD); customers only."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Response

from app.modules.auth.dependencies import RequireCustomer
from app.modules.orders.dependencies import CheckoutServiceDep, no_store
from app.modules.orders.schemas import OrderResponse, PlaceOrderRequest

IdempotencyKey = Annotated[
    str,
    Header(
        min_length=16,
        max_length=64,
        pattern=r"^[A-Za-z0-9_-]+$",
        description="Client-generated unique key (16 to 64 characters of A-Z a-z 0-9 _ -).",
    ),
]
PROBLEMS: dict[int | str, dict[str, Any]] = {
    200: {"description": "An identical earlier submission: the original order is returned."},
    401: {"description": "Not signed in (problem details)."},
    403: {"description": "CSRF validation failed (problem details)."},
    409: {
        "description": "`cart_empty`, `cart_changed`, `out_of_stock` or "
        "`idempotency_key_reused` (problem details)."
    },
    422: {"description": "Invalid request or Idempotency-Key header (problem details)."},
}

router = APIRouter(prefix="/orders", tags=["orders"], dependencies=[Depends(no_store)])


def user_id_of(customer: RequireCustomer) -> int:
    assert customer.user_id is not None  # noqa: S101 - RequireCustomer guarantees it
    return customer.user_id


@router.post(
    "",
    operation_id="orders_place",
    summary="Place an order from the cart with a simulated payment outcome",
    status_code=201,
    response_model=OrderResponse,
    responses=PROBLEMS,
)
async def place_order(
    body: PlaceOrderRequest,
    response: Response,
    customer: RequireCustomer,
    service: CheckoutServiceDep,
    idempotency_key: IdempotencyKey,
) -> OrderResponse:
    """201 for a new order (also when the simulated payment failed: the order is then
    `payment_failed`); 200 when the same key and body were already processed."""
    placed = await service.place_order(user_id_of(customer), idempotency_key, body)
    if not placed.created:
        response.status_code = 200
    return placed.order
