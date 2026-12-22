"""Row-level import logic: compare, create and update one product (SHOP-055).

Rules for optional values: a column that is absent or empty never clears an existing value;
specifications in the file are set key by key and other specifications are kept; the first
image is replaced only when the file carries one that differs.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import delete, func, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.admin_repository import NOW, AdminCatalogRepository
from app.modules.catalog.admin_support import search_text
from app.modules.catalog.domain import SpecValue
from app.modules.catalog.import_directory import ImportCategory
from app.modules.catalog.import_keys import brand_slug, comparable, derive_slug
from app.modules.catalog.import_models import ImportAction, ProductUpsert, RowOutcome
from app.modules.catalog.import_state import (
    ImageKey,
    Lookups,
    current_spec_sources,
    current_specs,
    first_images,
)
from app.modules.catalog.models import Product, ProductSpec
from app.modules.catalog.price_changes import record_price_change
from app.modules.catalog.type_words import type_words
from app.modules.inventory import InventoryService


def brand_key(row: ProductUpsert) -> str:
    return brand_slug(row.brand)


def _image_key(row: ProductUpsert) -> ImageKey | None:
    i = row.image
    return None if i is None else (i.url.lstrip("/"), i.license, i.attribution, i.alt_text)


def _sources_changed(row: ProductUpsert, product: Product, have: dict[str, str]) -> bool:
    """A verified file states its sources; a file without them never clears recorded ones."""
    source = row.provenance
    recorded = (product.source_name, product.source_url, product.verified_on)
    if source is not None and (source.name, source.url, source.verified_on) != recorded:
        return True
    return any(have.get(key) != url for key, url in row.specification_sources.items())


def _record_source(product: Product, row: ProductUpsert) -> None:
    if row.provenance is not None:
        product.source_name = row.provenance.name
        product.source_url = row.provenance.url
        product.verified_on = row.provenance.verified_on


class RowWriter:
    def __init__(
        self,
        session: AsyncSession,
        repository: AdminCatalogRepository,
        source: str,
        lookups: Lookups,
        now: datetime | None,
        *,
        authoritative: bool = False,
    ) -> None:
        self._session = session
        self._repository = repository
        self._source = source
        self._lookups = lookups
        self._now = now
        self._authoritative = authoritative
        self._specs: dict[int, dict[str, SpecValue]] = {}
        self._spec_sources: dict[int, dict[str, str]] = {}
        self._images: dict[int, ImageKey] = {}
        self._unchanged: list[int] = []

    async def preload(self, rows: Sequence[ProductUpsert]) -> None:
        ids = [p.id for r in rows if (p := self._lookups.by_external.get(r.external_id))]
        if ids:
            self._specs = await current_specs(self._session, ids)
            self._spec_sources = await current_spec_sources(self._session, ids)
            self._images = await first_images(self._session, ids)

    def changed(self, row: ProductUpsert, category: ImportCategory, product: Product) -> set[str]:
        have = self._specs.get(product.id, {})
        brand_id = self._lookups.brand_ids.get(brand_key(row))
        checks = {
            "name": row.name != product.name,
            "description": bool(row.description) and row.description != product.description,
            "price_cents": row.price_cents != product.price_cents,
            "gtin": (row.gtin is not None or self._authoritative) and row.gtin != product.gtin,
            "mpn": (row.mpn is not None or self._authoritative) and row.mpn != product.mpn,
            "brand": brand_id != product.brand_id,
            "category": category.id != product.category_id,
            "specifications": any(
                key not in have or comparable(v) != comparable(have[key])
                for key, v in row.specifications.items()
            )
            or bool(self._withdrawn(row, have)),
            "sources": _sources_changed(row, product, self._spec_sources.get(product.id, {})),
            "image": not self._authoritative
            and _image_key(row) not in (None, self._images.get(product.id)),
        }
        return {name for name, differs in checks.items() if differs}

    def _withdrawn(self, row: ProductUpsert, have: dict[str, SpecValue]) -> set[str]:
        """Recorded specifications an authoritative file no longer states."""
        return set(have) - set(row.specifications) if self._authoritative else set()

    def preview(
        self, row: ProductUpsert, category: ImportCategory, existing: Product | None
    ) -> RowOutcome:
        if existing is None:
            return RowOutcome(row.row_number, ImportAction.CREATED)
        changed = self.changed(row, category, existing)
        action = ImportAction.UPDATED if changed else ImportAction.UNCHANGED
        return RowOutcome(
            row.row_number, action, existing.id, price_changed="price_cents" in changed
        )

    async def write(
        self, row: ProductUpsert, category: ImportCategory, existing: Product | None, sku: str
    ) -> RowOutcome:
        if existing is None:
            return await self._create(row, category, sku)
        changed = self.changed(row, category, existing)
        if not changed:
            self._unchanged.append(existing.id)
            return RowOutcome(row.row_number, ImportAction.UNCHANGED, existing.id)
        await self._update(row, category, existing, changed)
        return RowOutcome(
            row.row_number,
            ImportAction.UPDATED,
            existing.id,
            price_changed="price_cents" in changed,
        )

    async def finish(self) -> None:
        """Stamp the products the file confirmed unchanged as synchronized (FR-IMP-006)."""
        if self._unchanged and self._now is not None:
            await self._session.execute(
                update(Product)
                .where(Product.id.in_(self._unchanged))
                .values(last_synced_at=self._now)
            )

    def _spec_rows(
        self, product_id: int, category: ImportCategory, row: ProductUpsert
    ) -> list[dict[str, Any]]:
        ids = {a.key: a.id for a in category.schema}
        return [
            {
                "product_id": product_id,
                "attribute_id": ids[key],
                "value_numeric": None if isinstance(v, bool | str) else v,
                "value_text": v if isinstance(v, str) else None,
                "value_bool": v if isinstance(v, bool) else None,
                "source_url": row.specification_sources.get(key),
            }
            for key, v in row.specifications.items()
        ]

    def _image_rows(self, product_id: int, row: ProductUpsert) -> list[dict[str, Any]]:
        key, image = _image_key(row), row.image
        if key is None or image is None or self._authoritative:
            return []
        return [
            {
                "product_id": product_id,
                "position": 0,
                "storage_key": key[0],
                "source_url": key[0] if key[0].startswith("https://") else None,
                "license": image.license,
                "attribution": image.attribution,
                "alt_text": image.alt_text,
                "source_page_url": image.source_page_url,
            }
        ]

    def _search_text(
        self,
        name: str,
        brand: str,
        sku: str,
        mpn: str | None,
        category: ImportCategory,
        specs: dict[str, SpecValue],
    ) -> str:
        """Verified products are also found by their type, which genuine names often omit."""
        schema = list(category.schema)
        extra = type_words(name, category.path, schema, specs) if self._authoritative else ()
        return search_text(name, brand, sku, mpn, schema, specs, extra)

    async def _create(self, row: ProductUpsert, category: ImportCategory, sku: str) -> RowOutcome:
        brand = await self._repository.brand(brand_key(row), row.brand)
        product = Product(
            sku=sku,
            slug=derive_slug(row.name, sku),
            category_id=category.id,
            brand_id=brand.id,
            name=row.name,
            description=row.description or "",
            mpn=row.mpn,
            gtin=row.gtin,
            price_cents=row.price_cents,
            status=row.status,
            source=self._source,
            external_id=row.external_id,
            last_synced_at=self._now,
            search_text=self._search_text(
                row.name, brand.name, sku, row.mpn, category, dict(row.specifications)
            ),
        )
        _record_source(product, row)
        self._session.add(product)
        await self._session.flush()
        await InventoryService(self._session).ensure_stock_row(product.id)
        specs = self._spec_rows(product.id, category, row)
        if specs:
            await self._session.execute(pg_insert(ProductSpec), specs)
        images = self._image_rows(product.id, row)
        if images:
            await self._repository.replace_images(product.id, images)
        self._lookups.brand_ids[brand_key(row)] = brand.id
        self._lookups.add(product, self._source)
        return RowOutcome(row.row_number, ImportAction.CREATED, product.id)

    async def _update(
        self, row: ProductUpsert, category: ImportCategory, product: Product, changed: set[str]
    ) -> None:
        old_price = product.price_cents
        brand = await self._repository.brand(brand_key(row), row.brand)
        have = self._specs.get(product.id, {})
        withdrawn = self._withdrawn(row, have)
        merged = {k: v for k, v in have.items() if k not in withdrawn} | dict(row.specifications)
        product.name = row.name
        product.description = row.description or product.description
        product.price_cents = row.price_cents
        keep = not self._authoritative
        product.gtin = row.gtin if row.gtin is not None or not keep else product.gtin
        product.mpn = row.mpn if row.mpn is not None or not keep else product.mpn
        product.brand_id, product.category_id = brand.id, category.id
        product.last_synced_at, product.updated_at = self._now, NOW
        _record_source(product, row)
        product.search_text = self._search_text(
            product.name, brand.name, product.sku, product.mpn, category, merged
        )
        if withdrawn:
            ids = [a.id for a in category.schema if a.key in withdrawn]
            await self._session.execute(
                delete(ProductSpec).where(
                    ProductSpec.product_id == product.id, ProductSpec.attribute_id.in_(ids)
                )
            )
        if changed & {"specifications", "sources"} and row.specifications:
            await self._upsert_specs(product.id, category, row)
        if "image" in changed:
            await self._repository.replace_images(product.id, self._image_rows(product.id, row))
        record_price_change(
            self._session,
            product.id,
            old_price,
            row.price_cents,
            source=self._source,
            changed_at=self._now,
        )
        await self._session.flush()
        self._lookups.add(product, self._source)

    async def _upsert_specs(
        self, product_id: int, category: ImportCategory, row: ProductUpsert
    ) -> None:
        rows = self._spec_rows(product_id, category, row)
        statement = pg_insert(ProductSpec)
        await self._session.execute(
            statement.on_conflict_do_update(
                index_elements=[ProductSpec.product_id, ProductSpec.attribute_id],
                set_={
                    "value_numeric": statement.excluded.value_numeric,
                    "value_text": statement.excluded.value_text,
                    "value_bool": statement.excluded.value_bool,
                    "source_url": func.coalesce(
                        statement.excluded.source_url, ProductSpec.source_url
                    ),
                },
            ),
            rows,
        )
