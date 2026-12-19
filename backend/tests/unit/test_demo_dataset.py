"""The expanded, generated demo dataset (SHOP-063, FR-IMP-023, AC-027)."""

from __future__ import annotations

from collections import Counter
from typing import Any

import pytest

from app.modules.catalog.demo_data import load_demo_dataset, parse_dataset
from app.modules.catalog.demo_gen import PROFILES, generate_products
from app.modules.catalog.demo_gen.gtin import check_digit, is_valid_gtin, restricted_gtin13
from app.modules.catalog.demo_models import DemoDataset, ProductDef
from app.modules.catalog.domain import CatalogValidationError, ProductStatus
from app.modules.imports.gtin import is_valid_gtin as import_is_valid_gtin
from app.modules.inventory import Availability
from app.modules.inventory.domain import availability_of


@pytest.fixture(scope="module")
def dataset() -> DemoDataset:
    return load_demo_dataset()


def active(dataset: DemoDataset) -> list[ProductDef]:
    return [p for p in dataset.products if p.status is ProductStatus.ACTIVE]


def test_at_least_500_active_products_in_every_top_level_category(dataset: DemoDataset) -> None:
    top = {c.slug for c in dataset.categories if c.depth == 0}
    per_top = Counter(p.category.split("/")[0] for p in active(dataset))
    assert len(active(dataset)) >= 500
    assert set(per_top) == top
    assert min(per_top.values()) >= 40
    assert len({p.category for p in active(dataset)}) >= 27  # subcategory coverage


def test_generation_is_deterministic() -> None:
    assert generate_products() == generate_products()
    assert load_demo_dataset() == load_demo_dataset()


def test_profiles_cover_distinct_existing_categories(dataset: DemoDataset) -> None:
    paths = ["/".join(c.path) for c in dataset.categories]
    categories = [p.category for p in PROFILES]
    assert len(set(categories)) == len(categories)
    assert set(categories) <= set(paths)


def test_generated_descriptions_are_plain_sentences(dataset: DemoDataset) -> None:
    """No raw specification values such as `wireless False` (they are listed separately)."""
    for product in dataset.products[60:]:
        assert product.description == (
            f"{product.name} is a synthetic demo product. Its specifications are listed below."
        )


def test_gtins_are_valid_unique_and_in_the_restricted_range(dataset: DemoDataset) -> None:
    gtins = [p.gtin for p in dataset.products[60:]]
    assert all(g is not None and is_valid_gtin(g) and import_is_valid_gtin(g) for g in gtins)
    assert all(g is not None and g.startswith("29") and len(g) == 13 for g in gtins)
    assert len(set(gtins)) == len(gtins)


def test_identifiers_are_unique(dataset: DemoDataset) -> None:
    products = dataset.products
    for field in ("external_id", "sku", "slug", "name"):
        values = [getattr(p, field) for p in products]
        assert len(set(values)) == len(values), field
    pairs = [(p.brand, p.mpn) for p in products]
    assert len(set(pairs)) == len(pairs)
    assert all(p.mpn for p in products)


def test_specs_follow_each_category_schema(dataset: DemoDataset) -> None:
    for product in dataset.products[60:]:
        schema = dataset.schemas[product.category_slug]
        assert set(product.specs) == {a.key for a in schema}


def test_prices_are_integer_cents_with_consistent_list_prices(dataset: DemoDataset) -> None:
    generated = dataset.products[60:]
    assert all(isinstance(p.price_cents, int) and p.price_cents >= 999 for p in generated)
    assert all(p.list_price_cents is None or p.list_price_cents > p.price_cents for p in generated)
    assert any(p.list_price_cents for p in generated)


def test_stock_covers_every_availability_category(dataset: DemoDataset) -> None:
    counts = Counter(
        availability_of(p.stock.on_hand, p.stock.low_stock_threshold) for p in active(dataset)
    )
    assert set(counts) == set(Availability)
    assert counts[Availability.LOW_STOCK] >= 20
    assert counts[Availability.OUT_OF_STOCK] >= 20
    assert counts[Availability.IN_STOCK] > counts[Availability.LOW_STOCK]


def test_statuses_reviews_and_images_are_synthetic(dataset: DemoDataset) -> None:
    generated = dataset.products[60:]
    assert {p.status for p in generated} == set(ProductStatus)
    assert all(r.author.startswith("Demo shopper ") for p in generated for r in p.reviews)
    assert any(p.reviews for p in generated)
    assert all(p.released_on.year in range(2023, 2027) for p in generated)


def test_gtin_check_digit_matches_known_codes() -> None:
    assert check_digit("400638133393") == 1  # the sample file's 4006381333931
    assert is_valid_gtin("4006381333931")
    assert not is_valid_gtin("4006381333932")
    assert not is_valid_gtin("40063813339")  # wrong length
    assert not is_valid_gtin("40063813339\uff13")  # non-ASCII digit
    assert is_valid_gtin(restricted_gtin13(7))


def test_a_product_with_a_bad_gtin_is_rejected() -> None:
    document: dict[str, Any] = generate_products()[0]
    product = {
        **document,
        "gtin": "2900000000610",
        "category": document["category"].rsplit("/", 1)[-1],
    }  # wrong check digit
    with pytest.raises(CatalogValidationError, match="gtin"):
        parse_dataset(_one_category(document), {"products": [product]})


def _one_category(document: dict[str, Any]) -> dict[str, Any]:
    """A category tree whose schema matches the document's specs."""

    def attribute(key: str, value: Any) -> dict[str, Any]:
        kind = (
            "boolean"
            if isinstance(value, bool)
            else "text"
            if isinstance(value, str)
            else "numeric"
        )
        return {"key": key, "name": key, "data_type": kind, "unit": None,
                "filterable": True, "comparable": True}  # fmt: skip

    slug = document["category"].rsplit("/", 1)[-1]
    attributes = [attribute(k, v) for k, v in document["specs"].items()]
    return {"categories": [{"slug": slug, "name": slug, "attributes": attributes, "children": []}]}


def test_a_malformed_hand_written_file_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.modules.catalog.demo_data._read", lambda name: [])
    with pytest.raises(CatalogValidationError, match="must be an object"):
        load_demo_dataset()
