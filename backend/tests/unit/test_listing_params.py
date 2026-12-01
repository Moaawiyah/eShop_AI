"""Listing and search parameter validation (ARCHITECTURE 8)."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from app.modules.catalog.params import AttributeFilter, ProductListParams, SearchParams


def test_attribute_filters_are_collected() -> None:
    params = ProductListParams.model_validate(
        {"attr.ram_gb": ["16", "32", "16"], "attr.screen_in.min": "13", "attr.screen_in.max": "15"}
    )
    assert params.attributes == {
        "ram_gb": AttributeFilter(values=("16", "32")),
        "screen_in": AttributeFilter(minimum="13", maximum="15"),
    }


def test_default_sort_depends_on_keywords() -> None:
    assert ProductListParams().effective_sort == "newest"
    assert ProductListParams(q="tv").effective_sort == "relevance"
    assert ProductListParams(q="tv", sort="price_asc").effective_sort == "price_asc"


@pytest.mark.parametrize(
    "data",
    [
        {"foo": "1"},
        {"attr.": "1"},
        {"attr.RAM": "1"},
        {"attr.ram_gb.avg": "1"},
        {"attr.ram_gb.min": ["1", "2"]},
        {"attr.ram_gb": "x" * 61},
        {"attr.ram_gb": [str(n) for n in range(21)]},
        {f"attr.k{n}": "1" for n in range(11)},
        {"brand": ["Not A Slug"]},
        {"brand": [f"b{n}" for n in range(21)]},
        {"price_min_cents": 500, "price_max_cents": 100},
        {"price_min_cents": -1},
        {"price_max_cents": 100_000_001},
        {"availability": ["sold_out"]},
        {"rating_min": 0},
        {"rating_min": 6},
        {"sort": "relevance"},
        {"sort": "name"},
        {"q": ""},
        {"q": "x" * 101},
        {"page": 201, "page_size": 50},
    ],
)
def test_invalid_parameters_are_rejected(data: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        ProductListParams.model_validate(data)


def test_search_requires_keywords() -> None:
    with pytest.raises(ValidationError):
        SearchParams.model_validate({})
    assert SearchParams(q="tv").effective_sort == "relevance"
