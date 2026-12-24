"""Public catalog interface for price synchronization (SHOP-059, FR-IMP-010..013).

`CatalogPriceSync.prices` lists the products a sync may reprice: those whose status is in the
statuses it was built with (active only by default; `draft` on request, never `archived`);
`apply_price` changes one price under a row lock and writes exactly one `price_history` row;
an archived product is refused. It never commits: the caller owns the transaction. A product
list price below the new price is cleared, because the catalog requires
`list_price_cents >= price_cents`.

Lock order for every price writer: the product row first, then its approval rows.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.modules.catalog.models import Product
from app.modules.catalog.price_changes import change_price


class PriceChangedError(AppError):
    status_code = 409
    code = "price_changed"
    title = "Price changed"

    def __init__(self) -> None:
        super().__init__("The product price changed since this proposal was made.")


class ProductGoneError(AppError):
    status_code = 409
    code = "price_product_unavailable"
    title = "Product unavailable"

    def __init__(self) -> None:
        super().__init__("The product no longer exists.")


class ProductArchivedError(AppError):
    status_code = 409
    code = "price_product_archived"
    title = "Product archived"

    def __init__(self) -> None:
        super().__init__("The product is archived and cannot be repriced.")


SYNCABLE_STATUSES = ("draft", "active")  # an archived product is never repriced


@dataclass(frozen=True, slots=True)
class SyncPrice:
    product_id: int
    sku: str
    price_cents: int


class CatalogPriceSync:
    def __init__(self, session: AsyncSession, statuses: Collection[str] = ("active",)) -> None:
        unknown = set(statuses) - set(SYNCABLE_STATUSES)
        if unknown or not statuses:
            raise ValueError(f"price sync statuses must be a subset of {SYNCABLE_STATUSES}")
        self._session = session
        self._statuses = sorted(set(statuses))

    async def prices(self, sources: Collection[str] = ()) -> list[SyncPrice]:
        """Products in the configured statuses, optionally only those of `sources`."""
        query = select(Product.id, Product.sku, Product.price_cents).where(
            Product.status.in_(self._statuses)
        )
        if sources:
            query = query.where(Product.source.in_(list(sources)))
        rows = await self._session.execute(query.order_by(Product.id))
        return [SyncPrice(r.id, r.sku, r.price_cents) for r in rows]

    async def lock(self, product_id: int) -> Product | None:
        """Lock the product row until the caller's transaction ends; the values are current."""
        return (
            await self._session.scalars(
                select(Product)
                .where(Product.id == product_id)
                .with_for_update(key_share=True)  # does not block rows that reference the product
                .execution_options(populate_existing=True)
            )
        ).first()

    async def lock_unchanged(self, seen: SyncPrice) -> bool:
        """Lock the product; False when its price or status left what `prices` reported."""
        product = await self.lock(seen.product_id)
        return (
            product is not None
            and product.price_cents == seen.price_cents
            and product.status in self._statuses
        )

    async def apply_price(
        self,
        product_id: int,
        new_cents: int,
        *,
        source: str,
        simulated: bool,
        now: datetime,
        expected_old: int | None = None,
        actor_user_id: int | None = None,
    ) -> bool:
        """Set the price; True when it changed (one history row), False when already equal.

        Raises `PriceChangedError` when `expected_old` is given and no longer matches.
        """
        product = await self.lock(product_id)
        if product is None:
            raise ProductGoneError
        if product.status == "archived":
            raise ProductArchivedError
        if expected_old is not None and product.price_cents != expected_old:
            if product.price_cents == new_cents:
                return False
            raise PriceChangedError
        if not change_price(
            self._session,
            product,
            new_cents,
            source=source,
            actor_user_id=actor_user_id,
            simulated=simulated,
        ):
            return False
        product.updated_at = now
        await self._session.flush()
        return True
