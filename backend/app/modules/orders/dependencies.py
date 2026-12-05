"""Order dependencies: services built from the request's session and configuration."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request, Response

from app.core.settings import Settings
from app.database.session import SessionDep
from app.modules.orders.checkout import CheckoutService
from app.modules.orders.domain import ShippingRates
from app.modules.orders.service import OrdersService
from app.modules.payments import PaymentAuthorizer


def no_store(response: Response) -> None:
    """Orders are personal data: never cached by browsers or shared caches."""
    response.headers["Cache-Control"] = "no-store"


def get_checkout_service(request: Request, session: SessionDep) -> CheckoutService:
    settings: Settings = request.app.state.settings
    authorizer: PaymentAuthorizer = request.app.state.payment_authorizer
    return CheckoutService(
        session,
        rates=ShippingRates(
            standard_cents=settings.shipping_standard_cents,
            express_cents=settings.shipping_express_cents,
            free_threshold_cents=settings.free_shipping_threshold_cents,
        ),
        authorizer=authorizer,
        max_quantity=settings.cart_max_quantity_per_item,
    )


def get_orders_service(session: SessionDep) -> OrdersService:
    return OrdersService(session)


CheckoutServiceDep = Annotated[CheckoutService, Depends(get_checkout_service)]
OrdersServiceDep = Annotated[OrdersService, Depends(get_orders_service)]
