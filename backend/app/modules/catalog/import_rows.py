"""Row-level import logic: compare, create and update one product (SHOP-055).

What a row may change is decided in `import_decision`; this writes it. Rules for optional
values: a column that is absent or empty never clears an existing value; specifications in the
file are set key by key and other specifications are kept; the first image is replaced only when
the file carries one that differs.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.admin_repository import NOW, AdminCatalogRepository
from app.modules.catalog.admin_support import search_text
from app.modules.catalog.domain import SpecValue
from app.modules.catalog.import_decision import changes, image_key
from app.modules.catalog.import_directory import ImportCategory
from app.modules.catalog.import_keys import brand_slug, derive_slug
from app.modules.catalog.import_models import ImportAction, ProductUpsert, RowOutcome
from app.modules.catalog.import_state import ImageKey, Lookups, current_specs, first_images
from app.modules.catalog.models import Product, ProductSpec
from app.modules.catalog.price_changes import change_price
from app.modules.inventory import InventoryService


def _outcome(row: ProductUpsert, product: Product, changed: set[str]) -> RowOutcome:
    return RowOutcome(
        row.row_number,
        ImportAction.UPDATED if changed else ImportAction.UNCHANGED,
        product.id,
        price_changed="price_cents" in changed,
    )


class RowWriter:
    def __init__(
        self,
        session: AsyncSession,
        repository: AdminCatalogRepository,
        source: str,
        lookups: Lookups,
        now: datetime | None,
    ) -> None:
        self._session = session
        self._repository = repository
        self._source = source
        self._lookups = lookups
        self._now = now
        self._specs: dict[int, dict[str, SpecValue]] = {}
        self._images: dict[int, ImageKey] = {}
        self._unchanged: list[int] = []

    async def preload(self, rows: Sequence[ProductUpsert]) -> None:
        ids = [p.id for r in rows if (p := self._lookups.by_external.get(r.external_id))]
        if ids:
            self._specs = await current_specs(self._session, ids)
            self._images = await first_images(self._session, ids)

    def _changes(self, row: ProductUpsert, category: ImportCategory, product: Product) -> set[str]:
        return changes(
            row,
            category,
            product,
            self._specs.get(product.id, {}),
            self._images.get(product.id),
            self._lookups.brand_id(brand_slug(row.brand)),
        )

    def preview(
        self, row: ProductUpsert, category: ImportCategory, existing: Product | None, sku: str
    ) -> RowOutcome:
        """The outcome of `write`; only the keys later rows are checked against change."""
        brand_id = self._lookups.brand_id(brand_slug(row.brand))
        if existing is None:
            self._lookups.skus.add(sku)
            self._lookups.slugs.add(derive_slug(row.name, sku))
            self._lookups.claim(sku, row.gtin, brand_id, row.mpn)
            return RowOutcome(row.row_number, ImportAction.CREATED)
        changed = self._changes(row, category, existing)
        if changed:
            self._rekey(row, existing, brand_id)
        return _outcome(row, existing, changed)

    def _rekey(self, row: ProductUpsert, product: Product, brand_id: int) -> None:
        """Before the product changes: release its keys and take the ones it will have."""
        self._lookups.rekeyed.add(product.sku)
        self._lookups.release(product.sku, product.gtin, product.brand_id, product.mpn)
        gtin, mpn = row.gtin or product.gtin, row.mpn or product.mpn
        self._lookups.claim(product.sku, gtin, brand_id, mpn)

    async def write(
        self, row: ProductUpsert, category: ImportCategory, existing: Product | None, sku: str
    ) -> RowOutcome:
        if existing is None:
            return await self._create(row, category, sku)
        changed = self._changes(row, category, existing)
        if changed:
            await self._update(row, category, existing, changed)
        else:
            self._unchanged.append(existing.id)
        return _outcome(row, existing, changed)

    async def finish(self) -> None:
        """Stamp the products the file confirmed unchanged as synchronized (FR-IMP-006)."""
        if self._unchanged and self._now is not None:
            await self._session.execute(
                update(Product)
                .where(Product.id.in_(self._unchanged))
                .values(last_synced_at=self._now)
            )

    def _spec_rows(
        self, product_id: int, category: ImportCategory, values: dict[str, SpecValue]
    ) -> list[dict[str, Any]]:
        ids = {a.key: a.id for a in category.schema}
        return [
            {
                "product_id": product_id,
                "attribute_id": ids[key],
                "value_numeric": None if isinstance(v, bool | str) else v,
                "value_text": v if isinstance(v, str) else None,
                "value_bool": v if isinstance(v, bool) else None,
            }
            for key, v in values.items()
        ]

    def _image_rows(self, product_id: int, row: ProductUpsert) -> list[dict[str, Any]]:
        key, image = image_key(row), row.image
        if key is None or image is None:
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
            }
        ]

    async def _create(self, row: ProductUpsert, category: ImportCategory, sku: str) -> RowOutcome:
        brand = await self._repository.brand(brand_slug(row.brand), row.brand)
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
            search_text=search_text(
                row.name, brand.name, sku, row.mpn, list(category.schema), dict(row.specifications)
            ),
        )
        self._session.add(product)
        await self._session.flush()
        await InventoryService(self._session).ensure_stock_row(product.id)
        specs = self._spec_rows(product.id, category, dict(row.specifications))
        if specs:
            await self._session.execute(pg_insert(ProductSpec), specs)
        images = self._image_rows(product.id, row)
        if images:
            await self._repository.replace_images(product.id, images)
        self._lookups.brand_ids[brand_slug(row.brand)] = brand.id
        self._lookups.see(product)
        return RowOutcome(row.row_number, ImportAction.CREATED, product.id)

    async def _update(
        self, row: ProductUpsert, category: ImportCategory, product: Product, changed: set[str]
    ) -> None:
        brand = await self._repository.brand(brand_slug(row.brand), row.brand)
        merged = {**self._specs.get(product.id, {}), **dict(row.specifications)}
        product.name = row.name
        product.description = row.description or product.description
        old_keys = (product.sku, product.gtin, product.brand_id, product.mpn)
        if "price_cents" in changed:
            change_price(self._session, product, row.price_cents, source=self._source)
        product.gtin = row.gtin if "gtin" in changed else product.gtin
        product.mpn = row.mpn if row.mpn is not None else product.mpn
        product.brand_id, product.category_id = brand.id, category.id
        product.last_synced_at, product.updated_at = self._now, NOW
        product.search_text = search_text(
            product.name, brand.name, product.sku, product.mpn, list(category.schema), merged
        )
        if "specifications" in changed:
            await self._upsert_specs(product.id, category, dict(row.specifications))
        if "image" in changed:
            await self._repository.replace_images(product.id, self._image_rows(product.id, row))
        await self._session.flush()
        self._lookups.release(*old_keys)
        self._lookups.see(product)
        self._lookups.brand_ids[brand_slug(row.brand)] = brand.id

    async def _upsert_specs(
        self, product_id: int, category: ImportCategory, values: dict[str, SpecValue]
    ) -> None:
        rows = self._spec_rows(product_id, category, values)
        statement = pg_insert(ProductSpec)
        await self._session.execute(
            statement.on_conflict_do_update(
                index_elements=[ProductSpec.product_id, ProductSpec.attribute_id],
                set_={
                    "value_numeric": statement.excluded.value_numeric,
                    "value_text": statement.excluded.value_text,
                    "value_bool": statement.excluded.value_bool,
                },
            ),
            rows,
        )
