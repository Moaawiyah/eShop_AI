"""Read side of the catalog import: what already exists, and which product holds each unique
key (SHOP-055). The dry run and the import keep these keys current row by row in the same way,
so a key that one row releases or takes is seen by every later row, whatever the batch size.
"""

from __future__ import annotations

from collections.abc import Collection, Iterator, Sequence
from dataclasses import dataclass, field

from sqlalchemy import Select, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.domain import SpecValue
from app.modules.catalog.import_keys import (
    brand_slug,
    comparable,
    derive_sku,
    derive_slug,
    gtin14,
    gtin_forms,
)
from app.modules.catalog.import_models import ProductUpsert
from app.modules.catalog.models import Brand, CategoryAttribute, Product, ProductImage, ProductSpec

ImageKey = tuple[str, str, str, str]  # storage key, licence, attribution, alt text
CHUNK = 1000  # values per IN list, and the most rows one import may lock at once


def sku_of(row: ProductUpsert) -> str:
    return row.sku or derive_sku(row.source, row.external_id)


@dataclass(slots=True)
class Lookups:
    """Existing products by external ID, and the SKU that owns each unique key."""

    by_external: dict[str, Product] = field(default_factory=dict)
    gtin_owner: dict[str, str] = field(default_factory=dict)  # GTIN-14 -> SKU
    mpn_owner: dict[tuple[int, str], str] = field(default_factory=dict)
    skus: set[str] = field(default_factory=set)
    slugs: set[str] = field(default_factory=set)
    brand_ids: dict[str, int] = field(default_factory=dict)
    rekeyed: set[str] = field(default_factory=set)  # SKUs a dry run changed: stored keys are old

    def see(self, product: Product) -> None:
        self.skus.add(product.sku)
        self.slugs.add(product.slug)
        if product.sku not in self.rekeyed:
            self.claim(product.sku, product.gtin, product.brand_id, product.mpn)

    def claim(self, sku: str, gtin: str | None, brand_id: int, mpn: str | None) -> None:
        if gtin:
            self.gtin_owner[gtin14(gtin)] = sku
        if mpn:
            self.mpn_owner[(brand_id, mpn)] = sku

    def release(self, sku: str, gtin: str | None, brand_id: int, mpn: str | None) -> None:
        if gtin and self.gtin_owner.get(gtin14(gtin)) == sku:
            del self.gtin_owner[gtin14(gtin)]
        if mpn and self.mpn_owner.get((brand_id, mpn)) == sku:
            del self.mpn_owner[(brand_id, mpn)]

    def brand_id(self, slug: str) -> int:
        """The brand's ID; a negative stand-in for a brand a dry run has not created."""
        return self.brand_ids.setdefault(slug, -len(self.brand_ids) - 1)


def _chunks[T](values: Collection[T]) -> Iterator[list[T]]:
    ordered = list(values)
    for start in range(0, len(ordered), CHUNK):
        yield ordered[start : start + CHUNK]


async def load_lookups(
    session: AsyncSession,
    source: str,
    rows: Sequence[ProductUpsert],
    *,
    lock: bool,
    into: Lookups | None = None,
) -> Lookups:
    """Chunked queries per key kind; `lock` takes row locks, in ID order like price sync, on
    the products matched by external ID (one query: `rows` must not exceed `CHUNK`).

    `into` carries a dry run's key owners to its next chunk of rows; only the products of the
    previous chunk are dropped, so memory does not grow with the products in the file."""
    found = Lookups() if into is None else into
    found.by_external = {}
    slugs = {brand_slug(r.brand) for r in rows}
    for part in _chunks(slugs):
        brands = await session.execute(select(Brand.slug, Brand.id).where(Brand.slug.in_(part)))
        found.brand_ids.update(dict(brands.all()))
    for ids in _chunks({r.external_id for r in rows}):
        query = select(Product).where(Product.source == source, Product.external_id.in_(ids))
        if lock:  # populate_existing: the locked values, not a copy read before the lock
            query = query.order_by(Product.id).with_for_update(key_share=True)
            query = query.execution_options(populate_existing=True)
        for product in await session.scalars(query):
            found.by_external[product.external_id] = product
            found.see(product)
    for statement in _other_keys(found, rows):
        for product in await session.scalars(statement):
            found.see(product)
    return found


def _other_keys(found: Lookups, rows: Sequence[ProductUpsert]) -> Iterator[Select[Product]]:
    """Queries for the products that hold a key some row asks for."""
    gtins = {form for r in rows if r.gtin for form in gtin_forms(r.gtin)}
    pairs: set[tuple[int, str]] = set()
    for row in rows:
        existing = found.by_external.get(row.external_id)
        mpn = row.mpn or (existing.mpn if existing else None)  # a kept MPN moves with the brand
        brand_id = found.brand_ids.get(brand_slug(row.brand))
        if mpn and brand_id is not None:
            pairs.add((brand_id, mpn))
    for part in _chunks(gtins):
        yield select(Product).where(Product.gtin.in_(part))
    for keys in _chunks(pairs):
        yield select(Product).where(tuple_(Product.brand_id, Product.mpn).in_(keys))
    for skus in _chunks({sku_of(r) for r in rows}):
        yield select(Product).where(Product.sku.in_(skus))
    for addresses in _chunks({derive_slug(r.name, sku_of(r)) for r in rows}):
        yield select(Product).where(Product.slug.in_(addresses))


async def current_specs(
    session: AsyncSession, product_ids: Sequence[int]
) -> dict[int, dict[str, SpecValue]]:
    result: dict[int, dict[str, SpecValue]] = {i: {} for i in product_ids}
    for ids in _chunks(product_ids):
        rows = await session.execute(
            select(
                ProductSpec.product_id,
                CategoryAttribute.key,
                ProductSpec.value_numeric,
                ProductSpec.value_text,
                ProductSpec.value_bool,
            )
            .join(CategoryAttribute, CategoryAttribute.id == ProductSpec.attribute_id)
            .where(ProductSpec.product_id.in_(ids))
        )
        for product_id, key, numeric, text, flag in rows:
            value: SpecValue | None = (
                flag if flag is not None else (numeric if numeric is not None else text)
            )
            if value is not None:
                result[product_id][key] = comparable(value)
    return result


async def first_images(session: AsyncSession, product_ids: Sequence[int]) -> dict[int, ImageKey]:
    found: dict[int, ImageKey] = {}
    for ids in _chunks(product_ids):
        rows = await session.scalars(
            select(ProductImage).where(ProductImage.product_id.in_(ids), ProductImage.position == 0)
        )
        for i in rows:
            found[i.product_id] = (i.storage_key, i.license, i.attribution, i.alt_text)
    return found
