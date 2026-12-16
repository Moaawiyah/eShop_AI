"""Demo dataset loading and validation (SHOP-025)."""

from __future__ import annotations

import copy
from decimal import Decimal
from typing import Any

import pytest

from app.modules.catalog.demo_data import brand_slug, load_demo_dataset, parse_dataset
from app.modules.catalog.domain import CatalogValidationError, ProductStatus


def _categories() -> dict[str, Any]:
    ram = {
        "key": "ram_gb",
        "name": "Memory",
        "data_type": "numeric",
        "unit": "GB",
        "filterable": True,
        "comparable": True,
    }
    colour = {**ram, "key": "colour", "name": "Colour", "data_type": "text", "unit": None}
    leaf = {"slug": "gaming", "name": "Gaming", "attributes": [colour], "children": []}
    top = {"slug": "laptops", "name": "Laptops", "attributes": [ram], "children": [leaf]}
    return {"categories": [top]}


def _product(**changes: Any) -> dict[str, Any]:
    product: dict[str, Any] = {
        "external_id": "demo-0001",
        "sku": "LAP-0001",
        "slug": "vexel-one",
        "name": "Vexel One",
        "brand": "Vexel",
        "category": "laptops/gaming",
        "mpn": "VX-1",
        "description": "A synthetic laptop.",
        "price_cents": 99900,
        "list_price_cents": 109900,
        "status": "active",
        "released_on": "2025-01-31",
        "stock": {"on_hand": 4, "low_stock_threshold": 2},
        "specs": {"ram_gb": 16, "colour": "Black"},
        "reviews": [{"author": "Demo A", "rating": 5, "title": "Good", "body": "Works."}],
    }
    product.update(changes)
    return product


def _parse(*products: dict[str, Any], categories: dict[str, Any] | None = None) -> Any:
    return parse_dataset(categories or _categories(), {"products": list(products)})


def test_shipped_dataset_loads() -> None:
    dataset = load_demo_dataset()
    top = [c for c in dataset.categories if c.depth == 0]
    active = [p for p in dataset.products if p.status is ProductStatus.ACTIVE]
    assert len(dataset.products) >= 60
    assert len(active) >= 500  # AC-027
    assert len(top) == 8
    assert {p.category.split("/")[0] for p in active} == {c.slug for c in top}
    assert max(c.depth for c in dataset.categories) >= 2
    assert sum(len(p.reviews) for p in dataset.products[:60]) == 164  # hand-written part


def test_shipped_specs_match_attribute_types() -> None:
    dataset = load_demo_dataset()
    kinds = {"numeric": Decimal, "text": str, "boolean": bool}
    for product in dataset.products:
        schema = dataset.schemas[product.category_slug]
        assert set(product.specs) == {a.key for a in schema}
        for attribute in schema:
            assert isinstance(product.specs[attribute.key], kinds[attribute.data_type.value])


def test_valid_small_dataset_normalizes_specs() -> None:
    dataset = _parse(_product(specs={"ram_gb": 16.0, "colour": " Black "}))
    assert dataset.products[0].specs == {"ram_gb": Decimal(16), "colour": "Black"}
    assert [c.depth for c in dataset.categories] == [0, 1]


def test_brand_slug() -> None:
    assert brand_slug("Arc & Wave Labs") == "arc-wave-labs"


def test_rejects_unknown_attribute() -> None:
    with pytest.raises(CatalogValidationError):
        _parse(_product(specs={"ram_gb": 16, "colour": "Black", "extra": 1}))


def test_rejects_missing_attribute() -> None:
    with pytest.raises(CatalogValidationError):
        _parse(_product(specs={"ram_gb": 16}))


def test_rejects_wrong_spec_type() -> None:
    with pytest.raises(CatalogValidationError):
        _parse(_product(specs={"ram_gb": "sixteen", "colour": "Black"}))


@pytest.mark.parametrize("price", [999.5, True, "100", -1])
def test_rejects_non_integer_or_negative_price(price: object) -> None:
    with pytest.raises(CatalogValidationError):
        _parse(_product(price_cents=price, list_price_cents=None))


def test_rejects_list_price_below_price() -> None:
    with pytest.raises(CatalogValidationError):
        _parse(_product(list_price_cents=100))


def test_rejects_missing_category() -> None:
    with pytest.raises(CatalogValidationError):
        _parse(_product(category="laptops/unknown"))


def test_rejects_category_not_a_full_path() -> None:
    with pytest.raises(CatalogValidationError):
        _parse(_product(category="gaming"))


@pytest.mark.parametrize("field", ["external_id", "sku", "slug"])
def test_rejects_duplicate_product_identifiers(field: str) -> None:
    second = _product(external_id="demo-0002", sku="LAP-0002", slug="vexel-two")
    second[field] = _product()[field]
    with pytest.raises(CatalogValidationError):
        _parse(_product(), second)


def test_rejects_duplicate_category_slug() -> None:
    categories = copy.deepcopy(_categories())
    categories["categories"].append({"slug": "gaming", "name": "Again"})
    with pytest.raises(CatalogValidationError):
        _parse(_product(), categories=categories)


def test_rejects_depth_over_three() -> None:
    node: dict[str, Any] = {"slug": "level-4", "name": "L4"}
    for depth in (3, 2, 1):
        node = {"slug": f"level-{depth}", "name": "L", "children": [node]}
    with pytest.raises(CatalogValidationError, match="deeper"):
        parse_dataset(
            {"categories": [{"slug": "level-0", "name": "L", "children": [node]}]}, {"products": []}
        )


def test_rejects_unknown_field_and_bad_slug() -> None:
    with pytest.raises(CatalogValidationError):
        _parse(_product(surprise=1))
    with pytest.raises(CatalogValidationError):
        _parse(_product(slug="Not A Slug"))


def test_rejects_shared_brand_slug() -> None:
    second = _product(external_id="demo-0002", sku="LAP-0002", slug="vexel-two", brand="VEXEL!")
    with pytest.raises(CatalogValidationError):
        _parse(_product(), second)
