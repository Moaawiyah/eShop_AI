"""The seeded k6 request pool (SHOP-081): determinism and valid catalog queries."""

from __future__ import annotations

import functools
import logging
import re
from urllib.parse import parse_qs

import pytest

from app.modules.catalog.params import ProductListParams, SearchParams
from perf import cli
from perf.commerce_loader import CROCKFORD, order_number
from perf.dataset import Dataset, DatasetSize, generate
from perf.workload import build_workload

SIZE = DatasetSize(products=400, customers=10, orders=10)


@functools.cache
def dataset() -> Dataset:
    return generate(11, SIZE)


def ids() -> dict[str, int]:
    return {p["external_id"]: n for n, p in enumerate(dataset().products, start=1)}


def test_same_seed_gives_the_same_workload() -> None:
    assert build_workload(11, dataset(), ids()) == build_workload(11, dataset(), ids())


def test_other_seed_gives_another_workload() -> None:
    other = build_workload(12, generate(12, SIZE), ids())
    assert other["listings"] != build_workload(11, dataset(), ids())["listings"]


def parse(query: str) -> dict[str, str | list[str]]:
    values = parse_qs(query, strict_parsing=True)
    # FastAPI hands list-typed parameters over as lists even for one value.
    return {k: v if k in {"availability", "brand"} else v[0] for k, v in values.items()}


def test_listing_queries_validate_and_carry_one_to_three_facets() -> None:
    for query in build_workload(11, dataset(), ids())["listings"]:
        values = parse(query)
        ProductListParams.model_validate(values)
        facets = [k for k in values if k not in {"category", "sort", "page"}]
        assert 1 <= len(facets) <= 3, query


def test_search_queries_validate() -> None:
    for query in build_workload(11, dataset(), ids())["searches"]:
        values = parse(query)
        assert values["q"]
        SearchParams.model_validate(values)


def test_product_pool_is_active_and_in_stock() -> None:
    by_slug = {p["slug"]: p for p in dataset().products}
    pool = build_workload(11, dataset(), ids())["products"]
    assert pool
    for entry in pool:
        product = by_slug[entry["slug"]]
        assert product["status"] == "active"
        assert product["stock"]["on_hand"] > product["stock"]["low_stock_threshold"]
        assert entry["price_cents"] == product["price_cents"]


def test_compare_groups_share_a_leaf_category() -> None:
    by_slug = {p["slug"]: p["category_slug"] for p in dataset().products}
    for group in build_workload(11, dataset(), ids())["compare_groups"]:
        assert 2 <= len(group) <= 4
        assert len({by_slug[slug] for slug in group}) == 1


def test_order_numbers_match_the_production_format_and_are_unique() -> None:
    numbers = {order_number(n) for n in range(1, 5_001)}
    assert len(numbers) == 5_000
    assert all(re.fullmatch(r"ES-[0-9A-HJKMNP-TV-Z]{10}", n) for n in numbers)
    assert set(CROCKFORD) == set("0123456789ABCDEFGHJKMNPQRSTVWXYZ")


def test_commerce_load_needs_a_password(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("POSTGRES_DB", "eshop_perf")
    monkeypatch.setenv("POSTGRES_PASSWORD", "x")
    monkeypatch.setenv("REDIS_PASSWORD", "x")
    monkeypatch.delenv("PERF_CUSTOMER_PASSWORD", raising=False)
    monkeypatch.setattr(cli, "Database", lambda *_: pytest.fail("must not connect"))
    with caplog.at_level(logging.ERROR):
        assert cli.main(["load", "--commerce"]) == 1
    assert "PERF_CUSTOMER_PASSWORD must be set" in caplog.text
