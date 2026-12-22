"""Read side of the catalog import: batched lookups of what already exists (SHOP-055)."""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass, field

from sqlalchemy import select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.domain import SpecValue
from app.modules.catalog.import_keys import comparable
from app.modules.catalog.models import Brand, CategoryAttribute, Product, ProductImage, ProductSpec

ImageKey = tuple[str, str, str, str]  # storage key, licence, attribution, alt text


@dataclass(slots=True)
class Lookups:
    """Products already known for one batch, kept current as the batch creates more."""

    by_external: dict[str, Product] = field(default_factory=dict)
    by_gtin: dict[str, Product] = field(default_factory=dict)
    by_brand_mpn: dict[tuple[int, str], Product] = field(default_factory=dict)
    sku_owner: dict[str, Product] = field(default_factory=dict)
    brand_ids: dict[str, int] = field(default_factory=dict)

    def add(self, product: Product, source: str) -> None:
        self.sku_owner[product.sku] = product
        if product.source == source:
            self.by_external[product.external_id] = product
        if product.gtin:
            self.by_gtin[product.gtin] = product
        if product.mpn:
            self.by_brand_mpn[(product.brand_id, product.mpn)] = product


async def load_lookups(
    session: AsyncSession,
    source: str,
    external_ids: Collection[str],
    gtins: Collection[str],
    brand_slugs: Collection[str],
    brand_mpns: Collection[tuple[str, str]],
    skus: Collection[str],
    *,
    lock: bool,
) -> Lookups:
    """One query per key kind; `lock` takes row locks on the products matched by external ID."""
    found = Lookups()
    brands = await session.execute(select(Brand.slug, Brand.id).where(Brand.slug.in_(brand_slugs)))
    found.brand_ids = dict(brands.all())
    ext_query = select(Product).where(
        Product.source == source, Product.external_id.in_(external_ids)
    )
    if lock:  # populate_existing: the locked values, not a copy read before the lock
        ext_query = ext_query.with_for_update().execution_options(populate_existing=True)
    for product in await session.scalars(ext_query):
        found.add(product, source)
    by_other_key = []
    if gtins:
        by_other_key.append(Product.gtin.in_(gtins))
    pairs = [(found.brand_ids[b], m) for b, m in brand_mpns if b in found.brand_ids]
    if pairs:
        by_other_key.append(tuple_(Product.brand_id, Product.mpn).in_(pairs))
    if skus:
        by_other_key.append(Product.sku.in_(skus))
    for condition in by_other_key:
        for product in await session.scalars(select(Product).where(condition)):
            found.add(product, source)
    return found


async def current_specs(
    session: AsyncSession, product_ids: Sequence[int]
) -> dict[int, dict[str, SpecValue]]:
    rows = await session.execute(
        select(
            ProductSpec.product_id,
            CategoryAttribute.key,
            ProductSpec.value_numeric,
            ProductSpec.value_text,
            ProductSpec.value_bool,
        )
        .join(CategoryAttribute, CategoryAttribute.id == ProductSpec.attribute_id)
        .where(ProductSpec.product_id.in_(product_ids))
    )
    result: dict[int, dict[str, SpecValue]] = {i: {} for i in product_ids}
    for product_id, key, numeric, text, flag in rows:
        value: SpecValue | None = (
            flag if flag is not None else (numeric if numeric is not None else text)
        )
        if value is not None:
            result[product_id][key] = comparable(value)
    return result


async def current_spec_sources(
    session: AsyncSession, product_ids: Sequence[int]
) -> dict[int, dict[str, str]]:
    """The recorded source page per specification; keys without one are absent."""
    rows = await session.execute(
        select(ProductSpec.product_id, CategoryAttribute.key, ProductSpec.source_url)
        .join(CategoryAttribute, CategoryAttribute.id == ProductSpec.attribute_id)
        .where(ProductSpec.product_id.in_(product_ids), ProductSpec.source_url.is_not(None))
    )
    result: dict[int, dict[str, str]] = {i: {} for i in product_ids}
    for product_id, key, url in rows:
        if url is not None:
            result[product_id][key] = url
    return result


async def first_images(session: AsyncSession, product_ids: Sequence[int]) -> dict[int, ImageKey]:
    rows = await session.execute(
        select(ProductImage).where(
            ProductImage.product_id.in_(product_ids), ProductImage.position == 0
        )
    )
    return {i.product_id: (i.storage_key, i.license, i.attribution, i.alt_text) for (i,) in rows}
