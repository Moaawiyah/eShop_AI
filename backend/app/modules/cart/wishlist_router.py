"""Wishlist endpoints under `/api/v1/me/wishlist` (FR-WISH-001, FR-WISH-002): customers only.

The caller's own list is the only one reachable: there is no user identifier in any path.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path

from app.modules.auth.dependencies import RequireCustomer
from app.modules.cart.dependencies import WishlistServiceDep, no_store
from app.modules.cart.schemas import CartResponse, WishlistResponse

ProductId = Annotated[int, Path(ge=1, le=9_223_372_036_854_775_807)]
PROBLEMS: dict[int | str, dict[str, Any]] = {
    401: {"description": "Not signed in (problem details)."},
    403: {"description": "CSRF validation failed (problem details)."},
    404: {"description": "Product not found or not active (problem details)."},
    409: {"description": "Not enough stock to move the product to the cart (problem details)."},
}

router = APIRouter(prefix="/me/wishlist", tags=["wishlist"], dependencies=[Depends(no_store)])


def _user_id(customer: RequireCustomer) -> int:
    assert customer.user_id is not None  # noqa: S101 - RequireCustomer guarantees it
    return customer.user_id


@router.get(
    "",
    operation_id="wishlist_list",
    summary="The signed-in customer's wishlist (active products only)",
    response_model=WishlistResponse,
    responses={401: PROBLEMS[401]},
)
async def list_wishlist(customer: RequireCustomer, service: WishlistServiceDep) -> WishlistResponse:
    return await service.list(_user_id(customer))


@router.put(
    "/{product_id}",
    operation_id="wishlist_add",
    summary="Add a product to the wishlist (idempotent)",
    response_model=WishlistResponse,
    responses={code: PROBLEMS[code] for code in (401, 403, 404)},
)
async def add_to_wishlist(
    product_id: ProductId, customer: RequireCustomer, service: WishlistServiceDep
) -> WishlistResponse:
    return await service.add(_user_id(customer), product_id)


@router.delete(
    "/{product_id}",
    operation_id="wishlist_remove",
    summary="Remove a product from the wishlist (also succeeds when it is not there)",
    response_model=WishlistResponse,
    responses={code: PROBLEMS[code] for code in (401, 403)},
)
async def remove_from_wishlist(
    product_id: ProductId, customer: RequireCustomer, service: WishlistServiceDep
) -> WishlistResponse:
    return await service.remove(_user_id(customer), product_id)


@router.post(
    "/{product_id}/move-to-cart",
    operation_id="wishlist_move_to_cart",
    summary="Move a wishlist product to the cart (one unit unless already in the cart)",
    response_model=CartResponse,
    responses={code: PROBLEMS[code] for code in (401, 403, 404, 409)},
)
async def move_to_cart(
    product_id: ProductId, customer: RequireCustomer, service: WishlistServiceDep
) -> CartResponse:
    return await service.move_to_cart(_user_id(customer), product_id)
