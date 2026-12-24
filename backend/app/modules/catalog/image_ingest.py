"""Public catalog interface for ingested product images (SHOP-062, ADR-0018).

`ProductImageIngest` records one remote image that the worker downloaded, re-encoded and
stored: its storage key plus licence, attribution, source URL, fetch time and hashes. The
partial unique index on `(product_id, source_url_hash)` makes it idempotent per product and
source URL. It never commits: the caller owns the transaction.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.import_models import ImportImage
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
    source_page_url: str | None = None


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

    async def is_current(self, product_id: int, image: ImportImage) -> bool:
        """The stored photograph is this file with this credit, and it is the only one."""
        rows = (
            await self._session.execute(
                select(
                    ProductImage.source_url,
                    ProductImage.license,
                    ProductImage.attribution,
                    ProductImage.alt_text,
                    ProductImage.source_page_url,
                ).where(ProductImage.product_id == product_id)
            )
        ).all()
        wanted = (
            image.url,
            image.license.lower(),
            image.attribution,
            image.alt_text,
            image.source_page_url,
        )
        return [tuple(row) for row in rows] == [wanted]

    async def want(self, product_id: int, ref: str | None) -> bool:
        """Record which photograph the latest verified import wants (None: none). True when an
        earlier import wanted another one, so that one's file may be stored."""
        previous = await self.lock_wanted(product_id)
        if previous != ref:
            await self._session.execute(
                update(Product).where(Product.id == product_id).values(photograph_ref=ref)
            )
        return previous is not None and previous != ref

    async def lock_wanted(self, product_id: int) -> str | None:
        """Lock the product row (ingestions of one product run one at a time) and read `want`."""
        wanted: str | None = await self._session.scalar(
            select(Product.photograph_ref).where(Product.id == product_id).with_for_update()
        )
        return wanted

    async def keep_only(self, product_id: int, url: str | None) -> bool:
        """Drop every image record except the file from `url` (None: all). True when any went."""
        statement = delete(ProductImage).where(ProductImage.product_id == product_id)
        if url is not None:
            statement = statement.where(
                ProductImage.source_url_hash.is_distinct_from(source_url_hash(url))
            )
        dropped = await self._session.scalars(statement.returning(ProductImage.id))
        return len(list(dropped)) > 0

    async def unreferenced(self, keys: Sequence[str]) -> list[str]:
        """The files no image record uses any more."""
        used = set(
            await self._session.scalars(
                select(ProductImage.storage_key).where(ProductImage.storage_key.in_(keys))
            )
        )
        return [key for key in keys if key not in used]

    async def update_credit(self, product_id: int, url: str, **credit: str | None) -> None:
        """Correct licence, attribution, alt text or source page of an ingested file."""
        await self._session.execute(
            update(ProductImage)
            .where(
                ProductImage.product_id == product_id,
                ProductImage.source_url_hash == source_url_hash(url),
            )
            .values(**credit)
        )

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
                source_page_url=image.source_page_url,
            )
            .on_conflict_do_nothing(
                index_elements=["product_id", "source_url_hash"],
                index_where=ProductImage.source_url_hash.is_not(None),
            )
            .returning(ProductImage.id)
        )
        return result.scalar_one_or_none() is not None
