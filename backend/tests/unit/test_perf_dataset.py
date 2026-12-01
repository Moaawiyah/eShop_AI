"""Performance dataset generator (SHOP-028, AC-028): counts, determinism and consistency."""

from __future__ import annotations

import functools
import hashlib
import json
from pathlib import Path

import pytest

from perf import DATASET_VERSION
from perf.commerce import ORDER_STATUSES
from perf.dataset import Dataset, DatasetSize, generate, render, write
from perf.taxonomy import LEAVES, TAXONOMY


@functools.cache
def default_dataset() -> Dataset:
    return generate()


def test_default_counts_match_ac_028() -> None:
    dataset = default_dataset()
    assert len(dataset.products) == 10_000
    assert len(dataset.customers) == 500
    assert len(dataset.orders) == 5_000
    assert len({p["external_id"] for p in dataset.products}) == 10_000
    assert len({p["slug"] for p in dataset.products}) == 10_000


def test_taxonomy_shape() -> None:
    assert len(TAXONOMY) == 8
    assert all(2 <= len(top.leaves) <= 4 for top in TAXONOMY)
    assert all(top.slug.startswith("perf-") for top in TAXONOMY)


def test_all_top_level_categories_and_leaves_are_used() -> None:
    used = {p["category_slug"] for p in default_dataset().products}
    assert used == {leaf.slug for _, leaf in LEAVES}
    top_of = {leaf.slug: top.slug for top, leaf in LEAVES}
    assert {top_of[slug] for slug in used} == {t.slug for t in TAXONOMY}


def test_same_seed_is_byte_identical_and_other_seed_differs() -> None:
    size = DatasetSize(products=300, customers=20, orders=50)
    first, second = render(generate(1, size)), render(generate(1, size))
    assert first == second
    assert render(generate(2, size))["products.jsonl"] != first["products.jsonl"]


def test_manifest_and_written_files(tmp_path: Path) -> None:
    size = DatasetSize(products=100, customers=10, orders=20)
    files = write(generate(5, size), tmp_path)
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    assert manifest["dataset_version"] == DATASET_VERSION
    assert manifest["seed"] == 5
    assert manifest["counts"]["products"] == 100
    for name, digest in manifest["sha256"].items():
        assert hashlib.sha256((tmp_path / name).read_bytes()).hexdigest() == digest
    assert files["manifest.json"] == (tmp_path / "manifest.json").read_bytes()


def test_money_is_integer_cents_and_totals_are_consistent() -> None:
    dataset = default_dataset()
    for product in dataset.products:
        assert type(product["price_cents"]) is int
        list_price = product["list_price_cents"]
        assert list_price is None or (
            type(list_price) is int and list_price >= product["price_cents"]
        )
    for order in dataset.orders:
        assert order["currency"] == "USD"
        assert order["status"] in ORDER_STATUSES
        for line in order["lines"]:
            assert type(line["unit_price_cents"]) is int
            assert line["line_total_cents"] == line["unit_price_cents"] * line["quantity"]
        subtotal = sum(line["line_total_cents"] for line in order["lines"])
        assert order["subtotal_cents"] == order["total_cents"] == subtotal


def test_orders_reference_existing_products_and_customers() -> None:
    dataset = default_dataset()
    skus = {p["external_id"]: p["sku"] for p in dataset.products}
    customers = {c["id"] for c in dataset.customers}
    for order in dataset.orders:
        assert order["customer_id"] in customers
        for line in order["lines"]:
            assert skus[line["product_external_id"]] == line["sku"]


def test_customers_are_synthetic_without_credentials() -> None:
    for customer in default_dataset().customers:
        assert customer["email"].endswith("@example.test")
        assert set(customer) == {"id", "display_name", "email", "created_at"}


def test_statuses_stock_and_ratings() -> None:
    products = default_dataset().products
    active = sum(p["status"] == "active" for p in products)
    assert 0.95 < active / len(products) < 0.99
    assert {p["status"] for p in products} == {"active", "draft", "archived"}
    categories = set()
    for p in products:
        on_hand, threshold = p["stock"]["on_hand"], p["stock"]["low_stock_threshold"]
        categories.add("out" if on_hand == 0 else "low" if on_hand <= threshold else "in")
        ratings = [r["rating"] for r in p["reviews"]]
        assert p["rating_count"] == len(ratings)
        assert (p["rating_average"] is None) == (not ratings)
        assert p["source"] == "perf"
    assert categories == {"in", "low", "out"}


def test_invalid_sizes_are_rejected() -> None:
    with pytest.raises(ValueError, match="products"):
        DatasetSize(products=5)
    with pytest.raises(ValueError, match="customers"):
        DatasetSize(products=100, customers=0)
