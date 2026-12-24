"""The one place that changes a price's history and applies the shared price rule
(FR-IMP-010, AC-025).

Every path that changes the price of an existing product (back-office edit, file import, price
synchronization and approval, demo re-seed) calls `record_price_change` while it holds the
product's row lock and before it commits, so the new price and its history row are one
transaction and the old price is the one actually replaced. Automated writers use
`change_price`, which also keeps the list price valid. Neither commits.
"""

from __future__ import annotations

from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.models import PriceHistory, Product


def record_price_change(
    session: AsyncSession,
    product_id: int,
    old_cents: int,
    new_cents: int,
    *,
    source: str,
    actor_user_id: int | None = None,
    simulated: bool = False,
) -> bool:
    """Add one history row when the price differs; False (nothing added) when it is equal.

    `actor_user_id` is the back-office user who made or approved the change; None for automated
    writers, whose job or run already records who started it. The database clock stamps the row
    when it is written, which is after the caller's row lock was granted, so the history of one
    product is in the order of its changes.
    """
    if old_cents == new_cents:
        return False
    row = PriceHistory(
        product_id=product_id,
        old_price_cents=old_cents,
        new_price_cents=new_cents,
        source=source,
        actor_user_id=actor_user_id,
        simulated=simulated,
    )
    row.changed_at = func.clock_timestamp()  # not `now()`: that is the transaction's start
    session.add(row)
    return True


def change_price(
    session: AsyncSession,
    product: Product,
    new_cents: int,
    *,
    source: str,
    actor_user_id: int | None = None,
    simulated: bool = False,
) -> bool:
    """Price sync, approval and import: record the change, set the price and clear a list price
    that is now below it (the catalog requires `list_price_cents >= price_cents`)."""
    if not record_price_change(
        session,
        product.id,
        product.price_cents,
        new_cents,
        source=source,
        actor_user_id=actor_user_id,
        simulated=simulated,
    ):
        return False
    product.price_cents = new_cents
    if product.list_price_cents is not None and product.list_price_cents < new_cents:
        product.list_price_cents = None
    return True
