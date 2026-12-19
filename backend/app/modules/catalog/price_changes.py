"""The one place that writes `price_history` (FR-IMP-010, AC-025).

Every path that changes the price of an existing product (back-office edit, file import, price
synchronization and approval, demo re-seed) calls `record_price_change` while it holds the
product's row lock and before it commits, so the new price and its history row are one
transaction and the old price is the one actually replaced. It never commits.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.models import PriceHistory


def record_price_change(
    session: AsyncSession,
    product_id: int,
    old_cents: int,
    new_cents: int,
    *,
    source: str,
    actor_user_id: int | None = None,
    simulated: bool = False,
    changed_at: datetime | None = None,
) -> bool:
    """Add one history row when the price differs; False (nothing added) when it is equal.

    `actor_user_id` is the back-office user who made or approved the change; None for automated
    writers, whose job or run already records who started it. Without `changed_at` the database
    stamps the row.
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
    if changed_at is not None:
        row.changed_at = changed_at
    session.add(row)
    return True
