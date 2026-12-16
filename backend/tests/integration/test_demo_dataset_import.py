"""Smoke test: the generated demo dataset exported in the SHOP-055 formats passes the import
dry run with zero errors (SHOP-063)."""

from __future__ import annotations

import csv
import io
import json
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.integrations.product_data.mock import MockProductData
from app.modules.catalog.demo_data import load_demo_dataset
from app.modules.catalog.demo_models import DemoDataset, ProductDef
from app.modules.catalog.domain import ProductStatus
from app.modules.catalog.seeding import CatalogSeeder
from app.modules.imports.dry_run import DryRunResult, dry_run

pytestmark = pytest.mark.anyio
FUZZY_THRESHOLD = 0.8  # the default of `IMPORT_FUZZY_THRESHOLD` (SHOP-061)
BASE = ("external_id", "name", "brand", "category", "price_cents", "description", "gtin", "mpn",
        "status", "image_url", "image_license", "image_attribution")  # fmt: skip


def cell(value: Any) -> Any:
    if isinstance(value, bool):
        return "true" if value else "false"
    return format(value, "f") if isinstance(value, Decimal) else value


def flat_row(product: ProductDef) -> dict[str, Any]:
    active = product.status is ProductStatus.ACTIVE
    row: dict[str, Any] = {
        "external_id": product.external_id, "name": product.name, "brand": product.brand,
        "category": product.category_slug, "price_cents": product.price_cents,
        "description": product.description, "gtin": product.gtin or "", "mpn": product.mpn or "",
        "status": "active" if active else "draft",
        "image_url": f"/demo/placeholders/{product.category.split('/')[0]}.svg",
        "image_license": "CC0-1.0", "image_attribution": "eShop_AI synthetic placeholder image",
    }  # fmt: skip
    return {**row, **{f"spec.{k}": cell(v) for k, v in product.specs.items()}}


def to_csv(products: list[ProductDef]) -> bytes:
    rows = [flat_row(p) for p in products]
    columns = [*BASE, *sorted({c for r in rows for c in r if c.startswith("spec.")})]
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=columns, restval="")
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue().encode()


async def check(session: AsyncSession, name: str, content: bytes) -> DryRunResult:
    parsed = MockProductData().parse_file(name, content)
    return await dry_run(session, "file-import", parsed, (), FUZZY_THRESHOLD)


async def seed_categories_only(session: AsyncSession, dataset: DemoDataset) -> None:
    await CatalogSeeder(session, DemoDataset(dataset.categories, (), dataset.schemas)).seed()


async def test_dataset_as_one_csv_per_top_level_category_passes_the_dry_run(
    session: AsyncSession,
) -> None:
    """One file per top-level category keeps each file under the 50-column import limit."""
    dataset = load_demo_dataset()
    await seed_categories_only(session, dataset)
    total = 0
    for top in (c.slug for c in dataset.categories if c.depth == 0):
        products = [p for p in dataset.products if p.category.split("/")[0] == top]
        result = await check(session, f"{top}.csv", to_csv(products))
        assert (result.invalid_rows, result.duplicate_rows, result.issues) == (0, 0, [])
        assert result.unknown_columns == []
        assert result.total_rows == result.valid_rows == result.would_create == len(products)
        total += result.would_create
    assert total == len(dataset.products) >= 500


async def test_a_slice_as_json_passes_the_dry_run(session: AsyncSession) -> None:
    dataset = load_demo_dataset()
    await seed_categories_only(session, dataset)
    rows = [flat_row(p) for p in dataset.products[60:160]]
    result = await check(session, "demo.json", json.dumps({"products": rows}).encode())
    assert (result.invalid_rows, result.duplicate_rows, result.issues) == (0, 0, [])
    assert result.would_create == 100


async def test_a_bad_gtin_in_the_export_is_reported(session: AsyncSession) -> None:
    dataset = load_demo_dataset()
    await seed_categories_only(session, dataset)
    broken = {**flat_row(dataset.products[70]), "gtin": "2900000000000"}  # wrong check digit
    result = await check(session, "demo.json", json.dumps({"products": [broken]}).encode())
    assert result.invalid_rows == 1
    assert result.issues[0].field == "gtin"
