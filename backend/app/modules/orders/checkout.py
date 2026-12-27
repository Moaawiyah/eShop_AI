"""Checkout use case (FR-CHK-001 to 007, FR-PAY-*, AC-012, AC-015, AC-016; ARCHITECTURE 2.9, 7.5).

Everything happens in ONE database transaction that this service commits:

1. serialize on the idempotency key, return the original order for a repeated key;
2. lock the cart, so one cart is paid once, then load its lines and the CURRENT catalog
   prices; refuse an empty cart (`cart_empty`) and a total that differs from the one the
   customer confirmed (`cart_changed`, nothing written);
3. lock the stock rows in ascending product order and verify them (`out_of_stock`);
4. run the payment simulator; approved: decrement stock, record movements, mark the order
   paid, clear the cart; otherwise: `payment_failed`, stock and cart unchanged.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.addresses import PostalAddress
from app.core.shipping import ShippingMethod, ShippingRates
from app.modules.cart import CartService
from app.modules.catalog import CatalogLookup, ProductInfo
from app.modules.inventory import InventoryService
from app.modules.orders import presenters
from app.modules.orders.domain import (
    OrderStatus,
    new_order_number,
    request_hash,
    simulated_tracking_number,
    transition,
)
from app.modules.orders.errors import (
    CartChangedError,
    CartEmptyError,
    IdempotencyKeyReusedError,
    OutOfStockError,
    ShippingAddressNotFoundError,
)
from app.modules.orders.models import Order, OrderItem
from app.modules.orders.repository import OrdersRepository
from app.modules.orders.schemas import OrderResponse, PlaceOrderRequest
from app.modules.orders.telemetry import observed_checkout
from app.modules.payments import PaymentAuthorizer, PaymentOutcome, PaymentResult, PaymentsService
from app.modules.users import AddressBook

logger = logging.getLogger(__name__)

FAILURE_NOTES = {
    PaymentOutcome.DECLINED: "Payment declined (simulated)",
    PaymentOutcome.PROCESSING_ERROR: "Payment could not be processed (simulated)",
}


@dataclass(frozen=True, slots=True)
class PlacedOrder:
    order: OrderResponse
    created: bool  # False when an identical earlier submission was returned (AC-016)


class CheckoutService:
    def __init__(
        self,
        session: AsyncSession,
        *,
        rates: ShippingRates,
        authorizer: PaymentAuthorizer,
        max_quantity: int,
    ) -> None:
        self._session = session
        self._rates = rates
        self._authorizer = authorizer
        self._repository = OrdersRepository(session)
        self._cart = CartService(session, max_quantity=max_quantity, rates=rates)
        self._catalog = CatalogLookup(session)
        self._inventory = InventoryService(session)
        self._payments = PaymentsService(session)

    async def place_order(self, user_id: int, key: str, body: PlaceOrderRequest) -> PlacedOrder:
        with observed_checkout() as checkout:
            placed = await self._place_once(user_id, key, body)
            checkout.placed(placed.order, created=placed.created)
            return placed

    async def _place_once(self, user_id: int, key: str, body: PlaceOrderRequest) -> PlacedOrder:
        digest = request_hash(body.model_dump(mode="json"))
        try:
            return await self._place(user_id, key, digest, body)
        except IntegrityError:
            # Backstop behind the advisory lock: the unique (user, key) constraint fired.
            await self._session.rollback()
            existing = await self._repository.by_key(user_id, key)
            if existing is None:
                raise
            return await self._replay(existing, digest)

    async def _place(
        self, user_id: int, key: str, digest: str, body: PlaceOrderRequest
    ) -> PlacedOrder:
        await self._repository.lock_idempotency_key(user_id, key)
        existing = await self._repository.by_key(user_id, key)
        if existing is not None:
            return await self._replay(existing, digest)
        address = await self._shipping_address(user_id, body)
        lines = await self._cart.checkout_lines(user_id)
        if not lines:
            raise CartEmptyError
        requested = {line.product_id: line.quantity for line in lines}
        infos = await self._catalog.by_ids(requested)
        items = [_snapshot(infos[line.product_id], line.quantity) for line in lines]
        subtotal = sum(item.line_total_cents for item in items)
        method = ShippingMethod(body.shipping_method)
        shipping = self._rates.cost_cents(method, subtotal)
        if subtotal + shipping != body.expected_total_cents:
            raise CartChangedError
        if any(not info.is_active for info in infos.values()):
            raise OutOfStockError
        if await self._inventory.lock_and_check(requested):
            raise OutOfStockError
        outcome = PaymentOutcome(body.payment_outcome)
        result = self._authorizer.authorize(
            subtotal + shipping, outcome, attempt_key=f"{user_id}:{key}"
        )
        order = Order(
            order_number=new_order_number(),
            user_id=user_id,
            status=OrderStatus.PENDING_PAYMENT.value,
            subtotal_cents=subtotal,
            shipping_cents=shipping,
            total_cents=subtotal + shipping,
            shipping_address=address.model_dump(mode="json"),
            shipping_method=method.value,
            idempotency_key=key,
            request_hash=digest,
        )
        await self._repository.add(order, items)
        self._repository.add_event(order.id, order.status, "Order placed")
        await self._payments.record_attempt(order.id, order.total_cents, result)
        await self._settle(order, result, requested, user_id)
        await self._session.commit()
        logger.info(
            "Order placed (order_number=%s status=%s total_cents=%d lines=%d)",
            order.order_number,
            order.status,
            order.total_cents,
            len(items),
        )
        return PlacedOrder(presenters.order_response(order, items, result.outcome), created=True)

    async def _settle(
        self, order: Order, result: PaymentResult, requested: dict[int, int], user_id: int
    ) -> None:
        """Apply the payment result to the order (and stock and cart when approved)."""
        current = OrderStatus(order.status)
        if result.approved:
            await self._inventory.decrement_for_order(requested, order.id)
            order.status = transition(current, OrderStatus.PAID).value
            order.tracking_number = simulated_tracking_number(order.order_number)
            self._repository.add_event(order.id, order.status, "Payment approved (simulated)")
            await self._cart.clear_cart(user_id)
        else:
            order.status = transition(current, OrderStatus.PAYMENT_FAILED).value
            self._repository.add_event(order.id, order.status, FAILURE_NOTES[result.outcome])

    async def _shipping_address(self, user_id: int, body: PlaceOrderRequest) -> PostalAddress:
        """The inline address, or a copy of one of the customer's own saved addresses."""
        if body.shipping_address is not None:
            return body.shipping_address
        assert body.address_id is not None  # noqa: S101 - the request model guarantees one
        saved = await AddressBook(self._session).get(user_id, body.address_id)
        if saved is None:
            raise ShippingAddressNotFoundError
        return saved.address

    async def _replay(self, existing: Order, digest: str) -> PlacedOrder:
        if existing.request_hash != digest:
            raise IdempotencyKeyReusedError
        items = (await self._repository.items([existing.id]))[existing.id]
        outcomes = await self._payments.latest_outcomes([existing.id])
        return PlacedOrder(
            presenters.order_response(existing, items, outcomes.get(existing.id)), created=False
        )


def _snapshot(info: ProductInfo, quantity: int) -> OrderItem:
    return OrderItem(
        product_id=info.product_id,
        sku=info.sku,
        product_name=info.name,
        unit_price_cents=info.price_cents,
        quantity=quantity,
        line_total_cents=info.price_cents * quantity,
    )
