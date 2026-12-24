"""Idempotent demo data seeder (SHOP-025, ARCHITECTURE 7.1.1).

Writes the dataset in one transaction owned by the seeder, with PostgreSQL
upserts keyed by natural keys, so running it again changes nothing. Stock goes
through the public inventory service.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.demo_data import brand_slug, load_demo_dataset
from app.modules.catalog.demo_models import AttributeDef, DemoDataset, FlatCategory, ProductDef
from app.modules.catalog.domain import ProductStatus, build_search_text, format_spec_value
from app.modules.catalog.models import (
    Brand,
    Category,
    CategoryAttribute,
    Product,
    ProductImage,
    ProductReview,
    ProductSpec,
)
from app.modules.catalog.price_changes import record_price_change
from app.modules.catalog.seeding_rows import (
    DEMO_SOURCE,
    DEMO_SYNCED_AT,
    REVIEW_COLUMNS,
    image_values,
    product_values,
    review_values,
    spec_values,
)
from app.modules.inventory import InventoryService


@dataclass(frozen=True)
class SeedSummary:
    categories: int
    attributes: int
    brands: int
    products: int
    active_products: int
    reviews: int


async def upsert(session: AsyncSession, model: Any, values: dict[str, Any], keys: list[Any]) -> int:
    statement = insert(model).values(**values)
    update_set = {k: v for k, v in values.items() if k not in {c.key for c in keys}}
    statement = statement.on_conflict_do_update(index_elements=keys, set_=update_set)
    return int((await session.execute(statement.returning(model.id))).scalar_one())


class TaxonomySeeder:
    """Upserts categories and attribute schemas by natural key; shared by both profiles."""

    def __init__(self, session: AsyncSession, categories: Sequence[FlatCategory]) -> None:
        self._session = session
        self._flat = categories

    async def seed(self) -> tuple[dict[str, int], dict[tuple[str, str], int]]:
        """Category and attribute IDs. The caller owns the transaction."""
        category_ids = await self._categories()
        return category_ids, await self._attributes(category_ids)

    async def _categories(self) -> dict[str, int]:
        ids: dict[str, int] = {}
        for category in self._flat:
            parent = category.parent_slug
            ids[category.slug] = await upsert(
                self._session,
                Category,
                {
                    "slug": category.slug,
                    "name": category.name,
                    "parent_id": ids[parent] if parent else None,
                    "depth": category.depth,
                    "sort_order": category.sort_order,
                    "updated_at": DEMO_SYNCED_AT,  # keeps re-seeding deterministic
                },
                [Category.slug],
            )
        return ids

    async def _attributes(self, category_ids: dict[str, int]) -> dict[tuple[str, str], int]:
        ids: dict[tuple[str, str], int] = {}
        for category in self._flat:
            for order, attribute in enumerate(category.attributes):
                ids[(category.slug, attribute.key)] = await upsert(
                    self._session,
                    CategoryAttribute,
                    {
                        "category_id": category_ids[category.slug],
                        "key": attribute.key,
                        "name": attribute.name,
                        "data_type": attribute.data_type.value,
                        "unit": attribute.unit,
                        "filterable": attribute.filterable,
                        "comparable": attribute.comparable,
                        "sort_order": order,
                    },
                    [CategoryAttribute.category_id, CategoryAttribute.key],
                )
        return ids


class CatalogSeeder:
    def __init__(self, session: AsyncSession, dataset: DemoDataset | None = None) -> None:
        self._session = session
        self._dataset = dataset or load_demo_dataset()
        self._categories_by_slug = {c.slug: c for c in self._dataset.categories}

    async def seed(self) -> SeedSummary:
        """Seed everything atomically; the session must not have a transaction open."""
        async with self._session.begin():
            taxonomy = TaxonomySeeder(self._session, self._dataset.categories)
            category_ids, attribute_ids = await taxonomy.seed()
            brand_ids = await self._brands()
            for product in self._dataset.products:
                await self._product(product, category_ids, brand_ids, attribute_ids)
            await self._archive_removed()
        products = self._dataset.products
        return SeedSummary(
            categories=len(self._dataset.categories),
            attributes=sum(len(c.attributes) for c in self._dataset.categories),
            brands=len(brand_ids),
            products=len(products),
            active_products=sum(p.status is ProductStatus.ACTIVE for p in products),
            reviews=sum(len(p.reviews) for p in products),
        )

    async def _brands(self) -> dict[str, int]:
        ids: dict[str, int] = {}
        for product in self._dataset.products:
            slug = brand_slug(product.brand)
            if slug not in ids:
                values = {"slug": slug, "name": product.brand}
                ids[slug] = await upsert(self._session, Brand, values, [Brand.slug])
        return ids

    def _search_text(self, product: ProductDef, schema: tuple[AttributeDef, ...]) -> str:
        specs = [format_spec_value(product.specs[a.key], a.unit) for a in schema]
        return build_search_text(product.name, product.brand, product.sku, product.mpn, specs)

    async def _product(
        self,
        product: ProductDef,
        category_ids: dict[str, int],
        brand_ids: dict[str, int],
        attribute_ids: dict[tuple[str, str], int],
    ) -> None:
        session = self._session
        schema = self._dataset.schemas[product.category_slug]
        values = product_values(product, category_ids, brand_ids[brand_slug(product.brand)])
        values["search_text"] = self._search_text(product, schema)
        old_price = await session.scalar(  # a re-seed may restore an edited demo price (AC-025)
            select(Product.price_cents)
            .where(Product.source == DEMO_SOURCE, Product.external_id == product.external_id)
            .with_for_update()
        )
        product_id = await upsert(
            self._session, Product, values, [Product.source, Product.external_id]
        )
        if old_price is not None:
            record_price_change(
                session, product_id, old_price, product.price_cents, source=DEMO_SOURCE
            )
        by_slug = self._categories_by_slug
        owners = {
            a.key: slug
            for slug in by_slug[product.category_slug].path
            for a in by_slug[slug].attributes
        }
        rows = [
            spec_values(product_id, attribute_ids[(owners[a.key], a.key)], a, product.specs[a.key])
            for a in schema
        ]
        await session.execute(
            delete(ProductSpec).where(
                ProductSpec.product_id == product_id,
                ProductSpec.attribute_id.not_in([r["attribute_id"] for r in rows]),
            )
        )
        spec_insert = insert(ProductSpec).values(rows)
        await session.execute(
            spec_insert.on_conflict_do_update(
                index_elements=[ProductSpec.product_id, ProductSpec.attribute_id],
                set_={
                    name: getattr(spec_insert.excluded, name)
                    for name in ("value_numeric", "value_text", "value_bool")
                },
            )
        )
        await upsert(
            self._session,
            ProductImage,
            image_values(product_id, product),
            [ProductImage.product_id, ProductImage.position],
        )
        await self._reviews(product_id, product)
        await InventoryService(session).set_stock(
            product_id, product.stock.on_hand, product.stock.low_stock_threshold
        )

    async def _reviews(self, product_id: int, product: ProductDef) -> None:
        rows = [review_values(product_id, product, n) for n in range(1, len(product.reviews) + 1)]
        keep = [r["external_id"] for r in rows]
        await self._session.execute(
            delete(ProductReview).where(
                ProductReview.product_id == product_id,
                ProductReview.source == DEMO_SOURCE,
                ProductReview.external_id.not_in(keep),
            )
        )
        if not rows:
            return
        statement = insert(ProductReview).values(rows)
        await self._session.execute(
            statement.on_conflict_do_update(
                index_elements=[ProductReview.source, ProductReview.external_id],
                set_={name: getattr(statement.excluded, name) for name in REVIEW_COLUMNS},
            )
        )

    async def _archive_removed(self) -> None:
        """Demo products missing from the dataset are archived, never deleted."""
        await self._session.execute(
            update(Product)
            .where(
                Product.source == DEMO_SOURCE,
                Product.external_id.not_in([p.external_id for p in self._dataset.products]),
                Product.status != ProductStatus.ARCHIVED.value,
            )
            .values(status=ProductStatus.ARCHIVED.value)
        )
