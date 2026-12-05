"""Map cart rows and catalog lookups to API models."""

from __future__ import annotations

from collections.abc import Sequence

from app.core.shipping import ShippingMethod, ShippingRates
from app.modules.cart.domain import Notice, NoticeCode, line_notices, line_total
from app.modules.cart.models import CartItem
from app.modules.cart.schemas import (
    CartLine,
    CartNotice,
    CartProduct,
    CartResponse,
    ProductImage,
    ShippingOption,
)
from app.modules.catalog import ProductInfo

MESSAGES = {
    NoticeCode.PRICE_CHANGED: "The price of this item has changed since you added it.",
    NoticeCode.AVAILABILITY_CHANGED: "Fewer units are available than in your cart.",
    NoticeCode.UNAVAILABLE: "This item is no longer available.",
}


def product_ref(info: ProductInfo) -> CartProduct:
    image = (
        ProductImage(url=info.image_url, alt_text=info.image_alt or "") if info.image_url else None
    )
    return CartProduct(
        product_id=info.product_id,
        slug=info.slug,
        name=info.name,
        brand_name=info.brand_name,
        image=image,
        availability=info.availability.value,
        unit_price_cents=info.price_cents,
    )


def notice(value: Notice) -> CartNotice:
    return CartNotice(
        code=value.code.value,
        message=MESSAGES[value.code],
        previous_price_cents=value.previous_price_cents,
        current_price_cents=value.current_price_cents,
    )


def cart_response(
    items: Sequence[CartItem],
    infos: dict[int, ProductInfo],
    on_hand: dict[int, int],
    rates: ShippingRates,
) -> CartResponse:
    lines = [
        CartLine(
            product=product_ref(infos[item.product_id]),
            quantity=item.quantity,
            line_total_cents=line_total(infos[item.product_id].price_cents, item.quantity),
            notices=[
                notice(n)
                for n in line_notices(
                    price_when_added=item.price_cents_when_added,
                    current_price=infos[item.product_id].price_cents,
                    is_active=infos[item.product_id].is_active,
                    quantity=item.quantity,
                    on_hand=on_hand.get(item.product_id, 0),
                )
            ],
        )
        for item in items
    ]
    subtotal = sum(line.line_total_cents for line in lines)
    return CartResponse(
        lines=lines,
        item_count=sum(line.quantity for line in lines),
        subtotal_cents=subtotal,
        shipping_options=shipping_options(subtotal, rates) if lines else [],
    )


def shipping_options(subtotal_cents: int, rates: ShippingRates) -> list[ShippingOption]:
    """The price and the total per shipping method, from the checkout's own rate function."""
    options = []
    for method in ShippingMethod:
        price = rates.cost_cents(method, subtotal_cents)
        options.append(
            ShippingOption(
                method=method.value, price_cents=price, total_cents=subtotal_cents + price
            )
        )
    return options
