"""Cart endpoints under `/api/v1/cart` (FR-CART-001 to 005): thin handlers over `CartService`."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path

from app.modules.cart.dependencies import (
    CartServiceDep,
    OptionalOwner,
    RequiredOwner,
    limit_guest_cart_write,
    no_store,
)
from app.modules.cart.schemas import CartResponse, SetQuantityRequest

ProductId = Annotated[int, Path(ge=1, le=9_223_372_036_854_775_807)]
PROBLEMS: dict[int | str, dict[str, Any]] = {
    403: {"description": "CSRF validation failed (problem details)."},
    404: {"description": "Product not found or not active (problem details)."},
    409: {
        "description": "Not enough stock (`insufficient_stock`), or the cart changed and nothing "
        "was saved (`cart_changed`); problem details."
    },
    422: {"description": "Invalid request or quantity (problem details)."},
    429: {"description": "Too many guest cart changes; see Retry-After (problem details)."},
}
GUEST_LIMIT = [Depends(limit_guest_cart_write)]

router = APIRouter(prefix="/cart", tags=["cart"], dependencies=[Depends(no_store)])


@router.get(
    "",
    operation_id="cart_get",
    summary="The current cart (empty without a session; never creates one)",
    response_model=CartResponse,
)
async def get_cart(owner: OptionalOwner, service: CartServiceDep) -> CartResponse:
    return await service.view(owner)


@router.put(
    "/items/{product_id}",
    operation_id="cart_set_item_quantity",
    summary="Set the quantity of a product in the cart (creates the cart when needed)",
    response_model=CartResponse,
    responses={code: PROBLEMS[code] for code in (403, 404, 409, 422, 429)},
    dependencies=GUEST_LIMIT,
)
async def set_item_quantity(
    product_id: ProductId,
    body: SetQuantityRequest,
    owner: RequiredOwner,
    service: CartServiceDep,
) -> CartResponse:
    return await service.set_quantity(owner, product_id, body.quantity)


@router.delete(
    "/items/{product_id}",
    operation_id="cart_remove_item",
    summary="Remove a product from the cart (also succeeds when it is not there)",
    response_model=CartResponse,
    responses={code: PROBLEMS[code] for code in (403, 409, 429)},
    dependencies=GUEST_LIMIT,
)
async def remove_item(
    product_id: ProductId, owner: RequiredOwner, service: CartServiceDep
) -> CartResponse:
    return await service.remove(owner, product_id)


@router.post(
    "/acknowledge-changes",
    operation_id="cart_acknowledge_changes",
    summary="Accept the current prices of all lines",
    response_model=CartResponse,
    responses={code: PROBLEMS[code] for code in (403, 409, 429)},
    dependencies=GUEST_LIMIT,
)
async def acknowledge_changes(owner: RequiredOwner, service: CartServiceDep) -> CartResponse:
    return await service.acknowledge_changes(owner)
