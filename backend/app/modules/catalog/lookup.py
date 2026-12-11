"""Public product lookup for other modules (ARCHITECTURE 3.3: cart, orders).

Unlike the storefront queries it also returns products that are no longer
active, so a cart can say that a line became unavailable. It carries the
availability category only, never a stock count.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.domain import ProductStatus
from app.modules.catalog.models import Brand, Product, ProductImage
from app.modules.catalog.presenters import image_url
from app.modules.catalog.repository import CatalogRepository
from app.modules.inventory import Availability, availability_rows


@dataclass(frozen=True, slots=True)
class ProductInfo:
    product_id: int
    sku: str
    slug: str
    name: str
    brand_name: str
    price_cents: int
    is_active: bool
    availability: Availability
    image_url: str | None
    image_alt: str | None


class CatalogLookup:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._repository = CatalogRepository(session)

    async def by_ids(self, product_ids: Iterable[int]) -> dict[int, ProductInfo]:
        """Products of any status that exist, keyed by ID; unknown IDs are absent."""
        ids = sorted(set(product_ids))
        if not ids:
            return {}
        availability = availability_rows()
        rows = await self._session.execute(
            select(
                Product,
                Brand.name,
                func.coalesce(availability.c.availability, Availability.OUT_OF_STOCK.value),
            )
            .join(Brand, Brand.id == Product.brand_id)
            .outerjoin(availability, availability.c.product_id == Product.id)
            .where(Product.id.in_(ids))
        )
        images = await self._repository.primary_images(ids)
        return {
            product.id: _info(product, brand, Availability(category), images.get(product.id))
            for product, brand, category in rows
        }

    async def search_ids(self, term: str, *, limit: int = 2000) -> list[int]:
        """IDs of products of any status whose name or SKU contains `term` (case-insensitive,
        wildcards escaped), lowest ID first; for back-office lists (SHOP-043)."""
        pattern = "%" + term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        rows = await self._session.execute(
            select(Product.id)
            .where(
                Product.name.ilike(pattern, escape="\\") | Product.sku.ilike(pattern, escape="\\")
            )
            .order_by(Product.id)
            .limit(limit)
        )
        return list(rows.scalars())


def _info(
    product: Product, brand_name: str, availability: Availability, image: ProductImage | None
) -> ProductInfo:
    return ProductInfo(
        product_id=product.id,
        sku=product.sku,
        slug=product.slug,
        name=product.name,
        brand_name=brand_name,
        price_cents=product.price_cents,
        is_active=product.status == ProductStatus.ACTIVE.value,
        availability=availability,
        image_url=image_url(image.storage_key) if image else None,
        image_alt=image.alt_text if image else None,
    )
