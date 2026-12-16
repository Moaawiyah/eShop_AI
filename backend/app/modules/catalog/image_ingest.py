"""Public catalog interface for ingested product images (SHOP-062, ADR-0018).

`ProductImageIngest` records one remote image that the worker downloaded, re-encoded and
stored: its storage key plus licence, attribution, source URL, fetch time and hashes. The
partial unique index on `(product_id, source_url_hash)` makes it idempotent per product and
source URL. It never commits: the caller owns the transaction.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.models import Product, ProductImage


def source_url_hash(url: str) -> str:
    return hashlib.sha256(url.encode()).hexdigest()


@dataclass(frozen=True, slots=True)
class IngestedImageRecord:
    storage_key: str
    sha256: str
    source_url: str
    license: str
    attribution: str
    alt_text: str
    fetched_at: datetime


class ProductImageIngest:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def product_exists(self, product_id: int) -> bool:
        found = await self._session.scalar(select(Product.id).where(Product.id == product_id))
        return found is not None

    async def already_ingested(self, product_id: int, url: str) -> bool:
        found = await self._session.scalar(
            select(ProductImage.id).where(
                ProductImage.product_id == product_id,
                ProductImage.source_url_hash == source_url_hash(url),
            )
        )
        return found is not None

    async def record(self, product_id: int, image: IngestedImageRecord) -> bool:
        """Append the image after the product's last one; False when already recorded."""
        # Lock the product row so two concurrent ingestions cannot pick the same position.
        await self._session.execute(
            select(Product.id).where(Product.id == product_id).with_for_update()
        )
        next_position = await self._session.scalar(
            select(func.coalesce(func.max(ProductImage.position) + 1, 0)).where(
                ProductImage.product_id == product_id
            )
        )
        result = await self._session.execute(
            insert(ProductImage)
            .values(
                product_id=product_id,
                storage_key=image.storage_key,
                source_url=image.source_url,
                license=image.license,
                attribution=image.attribution,
                alt_text=image.alt_text,
                position=next_position,
                fetched_at=image.fetched_at,
                sha256=image.sha256,
                source_url_hash=source_url_hash(image.source_url),
            )
            .on_conflict_do_nothing(
                index_elements=["product_id", "source_url_hash"],
                index_where=ProductImage.source_url_hash.is_not(None),
            )
            .returning(ProductImage.id)
        )
        return result.scalar_one_or_none() is not None
