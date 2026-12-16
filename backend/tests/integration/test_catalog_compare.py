"""CatalogService.compare against real PostgreSQL (SHOP-065, AC-029)."""

from __future__ import annotations

import json

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog import (
    CatalogService,
    InvalidComparisonError,
    ProductNotFoundError,
)
from tests.integration.catalog_fixture import build_catalog

pytestmark = pytest.mark.anyio
FORBIDDEN_KEYS = {"on_hand", "low_stock_threshold", "stock", "quantity", "inventory", "id"}


def keys(value: object) -> set[str]:
    if isinstance(value, dict):
        return set(value) | {k for v in value.values() for k in keys(v)}
    if isinstance(value, list):
        return {k for v in value for k in keys(v)}
    return set()


@pytest.fixture
async def service(session: AsyncSession) -> CatalogService:
    await build_catalog(session)
    return CatalogService(session)


async def test_compare_aligns_specifications_by_attribute(service: CatalogService) -> None:
    result = await service.compare(["vexel-strider", "lumora-aero"])
    assert [p.slug for p in result.products] == ["vexel-strider", "lumora-aero"]
    rows = {r.key: r for r in result.rows}
    assert list(rows) == ["ram_gb", "screen_size_in", "gpu"]  # category order, union
    assert [c.display if c else None for c in rows["ram_gb"].cells] == ["16 GB", "8 GB"]
    assert rows["ram_gb"].differs is True
    assert rows["gpu"].cells[1] is None  # the second laptop has no GPU spec


async def test_compare_returns_prices_availability_categories_and_images(
    service: CatalogService,
) -> None:
    result = await service.compare(["vexel-strider", "lumora-aero", "vexel-buds"])
    assert [(p.price_cents, p.availability) for p in result.products] == [
        (150000, "in_stock"),
        (90000, "low_stock"),
        (5000, "out_of_stock"),
    ]
    assert all(p.image is not None for p in result.products)


async def test_compare_exposes_no_stock_numbers(service: CatalogService) -> None:
    result = await service.compare(["vexel-strider", "lumora-aero", "vexel-buds", "lumora-pods"])
    body = result.model_dump(mode="json")
    assert not keys(body) & FORBIDDEN_KEYS
    assert {p["availability"] for p in body["products"]} <= {
        "in_stock",
        "low_stock",
        "out_of_stock",
    }
    text = json.dumps(body)
    assert '"on_hand"' not in text
    assert '"low_stock_threshold"' not in text
    assert "stock" not in {k for r in body["rows"] for k in r}  # no stock attribute rows


async def test_compare_accepts_exactly_four_and_dedupes_repeats(service: CatalogService) -> None:
    four = ["vexel-strider", "lumora-aero", "vexel-buds", "lumora-pods"]
    assert len((await service.compare(four)).products) == 4
    repeated = await service.compare(["vexel-buds", "vexel-buds", "lumora-pods"])
    assert [p.slug for p in repeated.products] == ["vexel-buds", "lumora-pods"]


async def test_compare_rejects_more_than_four_and_none(service: CatalogService) -> None:
    five = ["vexel-strider", "lumora-aero", "vexel-buds", "lumora-pods", "old-model"]
    with pytest.raises(InvalidComparisonError):
        await service.compare(five)
    with pytest.raises(InvalidComparisonError):
        await service.compare([])


@pytest.mark.parametrize("bad", ["no-such-product", "old-model", "draft-model"])
async def test_compare_rejects_unknown_archived_and_draft_products(
    service: CatalogService, bad: str
) -> None:
    with pytest.raises(ProductNotFoundError):
        await service.compare(["vexel-strider", bad])


async def test_compare_matches_the_detail_endpoint_specifications(service: CatalogService) -> None:
    detail = await service.product("vexel-strider")
    result = await service.compare(["vexel-strider"])
    assert [c for r in result.rows for c in r.cells] == detail.specifications
