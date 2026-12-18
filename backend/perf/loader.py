"""Load the performance dataset into a `*_perf` database (batched Core inserts).

Library function only: the caller owns the transaction and the database guard
(`perf.guard`). Reloading replaces ALL catalog and inventory rows, so it must
never run against another database. The catalog has no public write service
yet, so this tooling inserts through the catalog tables directly (as the test
factories do); stock goes through the public `InventoryService`.
Customers and orders stay in files until their tables exist (M3, M4).
"""

from __future__ import annotations

import logging
from collections.abc import Iterator, Sequence
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import Table, delete, func, insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.model_registry import metadata
from app.modules.catalog.domain import AttributeType
from app.modules.catalog.models import (
    Brand,
    Category,
    CategoryAttribute,
    Product,
    ProductImage,
    ProductReview,
    ProductSpec,
)
from app.modules.inventory import InventoryService, availability_rows
from perf import SOURCE
from perf.dataset import Dataset
from perf.guard import ensure_clearable
from perf.products import Record
from perf.taxonomy import OWNERS, TAXONOMY, AttributeDef

logger = logging.getLogger(__name__)
BATCH_SIZE = 1000
# Children first (foreign keys use RESTRICT), after `inventory_items`.
CLEAR_ORDER: tuple[type, ...] = (
    ProductReview,
    ProductImage,
    ProductSpec,
    Product,
    CategoryAttribute,
    Category,
    Brand,
)


# Synthetic products show the storefront's own placeholder illustrations (as the demo catalog
# does), so image requests resolve to small static files instead of 404 pages (SHOP-081).
PLACEHOLDERS = {
    "perf-computers": "laptops-computers",
    "perf-phones": "smartphones-tablets",
    "perf-audio": "audio",
    "perf-gaming": "gaming-consoles-accessories",
    "perf-tv-video": "tvs-monitors",
}
DEFAULT_PLACEHOLDER = "electronics-accessories"
LEAF_TOP = {leaf.slug: top.slug for top in TAXONOMY for leaf in top.leaves}


def placeholder_key(category_slug: str) -> str:
    name = PLACEHOLDERS.get(LEAF_TOP[category_slug], DEFAULT_PLACEHOLDER)
    return f"demo/placeholders/{name}.svg"


def table(model: type) -> Table:
    return model.__table__  # type: ignore[attr-defined, no-any-return]


def batches(rows: Sequence[Any]) -> Iterator[Sequence[Any]]:
    for start in range(0, len(rows), BATCH_SIZE):
        yield rows[start : start + BATCH_SIZE]


async def insert_returning(
    session: AsyncSession, model: type, rows: Sequence[dict[str, Any]], *keys: str
) -> list[tuple[Any, ...]]:
    """Batched multi-row insert; returns `(id, *keys)` of every inserted row."""
    target = table(model)
    returned: list[tuple[Any, ...]] = []
    for chunk in batches(rows):
        statement = insert(target).returning(target.c.id, *(target.c[k] for k in keys))
        returned.extend(tuple(r) for r in await session.execute(statement, list(chunk)))
    return returned


async def insert_plain(session: AsyncSession, model: type, rows: Sequence[dict[str, Any]]) -> None:
    for chunk in batches(rows):
        await session.execute(insert(table(model)), list(chunk))


async def clear(session: AsyncSession) -> None:
    """Delete every catalog and inventory row; only in `*_perf` or `*_test` databases."""
    await ensure_clearable(session)
    await session.execute(delete(metadata.tables["inventory_items"]))
    for model in CLEAR_ORDER:
        await session.execute(delete(table(model)))


def attribute_rows(category_id: int, definitions: tuple[AttributeDef, ...]) -> list[dict[str, Any]]:
    return [
        {
            "category_id": category_id,
            "key": d.key,
            "name": d.name,
            "data_type": d.data_type.value,
            "unit": d.unit,
            "filterable": True,
            "comparable": True,
            "sort_order": order,
        }
        for order, d in enumerate(definitions)
    ]


async def load_taxonomy(session: AsyncSession) -> tuple[dict[str, int], dict[tuple[int, str], int]]:
    """Insert categories and attributes; returns slug -> id and (category id, key) -> id."""
    tops = [
        {"slug": t.slug, "name": t.name, "depth": 0, "sort_order": i}
        for i, t in enumerate(TAXONOMY)
    ]
    category_ids = {
        slug: cid for cid, slug in await insert_returning(session, Category, tops, "slug")
    }
    leaves = [
        {
            "slug": lf.slug,
            "name": lf.name,
            "depth": 1,
            "sort_order": i,
            "parent_id": category_ids[t.slug],
        }
        for t in TAXONOMY
        for i, lf in enumerate(t.leaves)
    ]
    category_ids |= {
        slug: cid for cid, slug in await insert_returning(session, Category, leaves, "slug")
    }
    rows = [r for o in OWNERS for r in attribute_rows(category_ids[o.slug], o.attributes)]
    returned = await insert_returning(session, CategoryAttribute, rows, "category_id", "key")
    return category_ids, {(cat, key): aid for aid, cat, key in returned}


def spec_row(product_id: int, attribute_id: int, definition: AttributeDef, value: Any) -> Record:
    row: Record = {
        "product_id": product_id,
        "attribute_id": attribute_id,
        "value_numeric": None,
        "value_text": None,
        "value_bool": None,
    }
    match definition.data_type:
        case AttributeType.NUMERIC:
            row["value_numeric"] = Decimal(value)
        case AttributeType.TEXT:
            row["value_text"] = value
        case AttributeType.BOOLEAN:
            row["value_bool"] = value
    return row


async def load_dataset(session: AsyncSession, dataset: Dataset) -> dict[str, int]:
    """Replace all catalog and inventory data with the dataset; the caller commits."""
    await clear(session)
    category_ids, attribute_ids = await load_taxonomy(session)
    brand_ids = {
        slug: bid
        for bid, slug in await insert_returning(
            session, Brand, [{"slug": b.lower(), "name": b} for b in dataset.brands], "slug"
        )
    }
    definitions = {(category_ids[o.slug], d.key): d for o in OWNERS for d in o.attributes}
    parents = {lf.slug: category_ids[t.slug] for t in TAXONOMY for lf in t.leaves}
    for chunk in batches(dataset.products):
        await load_product_chunk(
            session, chunk, category_ids, parents, brand_ids, attribute_ids, definitions
        )
    counts = await row_counts(session)
    logger.info("Performance dataset loaded", extra={"counts": counts})
    return counts


async def load_product_chunk(
    session: AsyncSession,
    chunk: Sequence[Record],
    category_ids: dict[str, int],
    parents: dict[str, int],
    brand_ids: dict[str, int],
    attribute_ids: dict[tuple[int, str], int],
    definitions: dict[tuple[int, str], AttributeDef],
) -> None:
    rows = [
        {
            **{k: p[k] for k in ("sku", "slug", "name", "description", "mpn", "gtin", "status")},
            **{k: p[k] for k in ("price_cents", "list_price_cents", "rating_count", "search_text")},
            "category_id": category_ids[p["category_slug"]],
            "brand_id": brand_ids[p["brand"].lower()],
            "source": SOURCE,
            "external_id": p["external_id"],
            "rating_average": Decimal(p["rating_average"]) if p["rating_average"] else None,
            "created_at": datetime.fromisoformat(p["created_at"]),
            "updated_at": datetime.fromisoformat(p["created_at"]),
        }
        for p in chunk
    ]
    ids = {ext: pid for pid, ext in await insert_returning(session, Product, rows, "external_id")}
    specs: list[Record] = []
    reviews: list[Record] = []
    images: list[Record] = []
    stock: list[tuple[int, int, int]] = []
    for p in chunk:
        pid, parent, leaf_id = (
            ids[p["external_id"]],
            parents[p["category_slug"]],
            category_ids[p["category_slug"]],
        )
        for s in p["specs"]:
            owner = leaf_id if (leaf_id, s["key"]) in attribute_ids else parent
            key = (owner, s["key"])
            specs.append(spec_row(pid, attribute_ids[key], definitions[key], s["value"]))
        reviews += [
            {
                **r,
                "product_id": pid,
                "is_demo": True,
                "source": SOURCE,
                "created_at": datetime.fromisoformat(r["created_at"]),
            }
            for r in p["reviews"]
        ]
        images.append(
            {
                "product_id": pid,
                "storage_key": placeholder_key(p["category_slug"]),
                "source_url": None,
                "license": "synthetic",
                "attribution": "Synthetic performance data",
                "alt_text": p["name"],
                "position": 0,
            }
        )
        stock.append((pid, p["stock"]["on_hand"], p["stock"]["low_stock_threshold"]))
    await insert_plain(session, ProductSpec, specs)
    await insert_plain(session, ProductReview, reviews)
    await insert_plain(session, ProductImage, images)
    await InventoryService(session).set_stock_many(stock)


async def row_counts(session: AsyncSession) -> dict[str, int]:
    """Row counts of the loaded tables (also recorded with every benchmark)."""
    models: dict[str, type] = {
        "products": Product,
        "brands": Brand,
        "categories": Category,
        "category_attributes": CategoryAttribute,
        "product_specs": ProductSpec,
        "product_reviews": ProductReview,
        "product_images": ProductImage,
    }
    counts = {
        name: (await session.execute(select(func.count()).select_from(table(model)))).scalar_one()
        for name, model in models.items()
    }
    # Only the public availability selectable is available outside the inventory module.
    stocked = select(func.count()).select_from(availability_rows())
    counts["inventory_items"] = (await session.execute(stocked)).scalar_one()
    return counts
