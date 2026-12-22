"""Validated query parameters for product listings and search (ARCHITECTURE 8).

Unknown parameters are rejected with 422. Attribute filters use the
`attr.<key>`, `attr.<key>.min` and `attr.<key>.max` form; their keys and
values are checked against the category schema by the service. The deepest
reachable result is capped so a request cannot force an expensive offset.
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, model_validator

from app.modules.catalog.domain import MAX_PRICE_CENTS
from app.modules.catalog.query_text import MAX_QUERY_LENGTH

MAX_PAGE_SIZE = 100
MAX_RESULT_WINDOW = 10_000
MAX_LIST_VALUES = 20
MAX_ATTRIBUTE_FILTERS = 10
MAX_FILTER_VALUE_LENGTH = 60
SLUG = r"^[a-z0-9]+(-[a-z0-9]+)*$"
_ATTRIBUTE_PARAM = re.compile(r"^attr\.([a-z][a-z0-9_]{0,62})(?:\.(min|max))?$")

ListingSort = Literal["relevance", "newest", "price_asc", "price_desc", "rating"]
AvailabilityFilter = Literal["in_stock", "low_stock", "out_of_stock"]


class PageParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    page: int = Field(default=1, ge=1, description="1-based page number.")
    page_size: int = Field(default=24, ge=1, le=MAX_PAGE_SIZE)

    @model_validator(mode="after")
    def _limit_depth(self) -> PageParams:
        if self.page * self.page_size > MAX_RESULT_WINDOW:
            raise ValueError(f"page * page_size must not exceed {MAX_RESULT_WINDOW}")
        return self

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.page_size


class AttributeFilter(BaseModel):
    model_config = ConfigDict(frozen=True)

    values: tuple[str, ...] = ()
    minimum: str | None = None
    maximum: str | None = None


class ProductListParams(PageParams):
    """Also accepts `attr.<key>` (repeatable) and `attr.<key>.min|max` for the
    filterable attributes of the selected category."""

    model_config = ConfigDict(extra="allow")

    q: str | None = Field(
        default=None, min_length=1, max_length=MAX_QUERY_LENGTH, description="Keywords."
    )
    category: str | None = Field(
        default=None,
        max_length=80,
        pattern=SLUG,
        description="Category slug; includes its subcategories.",
    )
    brand: list[str] = Field(default_factory=list, max_length=MAX_LIST_VALUES)
    price_min_cents: int | None = Field(default=None, ge=0, le=MAX_PRICE_CENTS)
    price_max_cents: int | None = Field(default=None, ge=0, le=MAX_PRICE_CENTS)
    availability: list[AvailabilityFilter] = Field(default_factory=list, max_length=3)
    has_photo: bool | None = Field(
        default=None, description="Only products with (true) or without (false) an image."
    )
    rating_min: int | None = Field(default=None, ge=1, le=5)
    sort: ListingSort | None = Field(
        default=None, description="Defaults to `relevance` with `q`, otherwise `newest`."
    )
    _attributes: dict[str, AttributeFilter] = PrivateAttr(default_factory=dict)

    @property
    def attributes(self) -> dict[str, AttributeFilter]:
        return self._attributes

    @property
    def effective_sort(self) -> ListingSort:
        return self.sort or ("relevance" if self.q is not None else "newest")

    @model_validator(mode="after")
    def _check_filters(self) -> ProductListParams:
        if any(re.fullmatch(SLUG, b) is None or len(b) > 80 for b in self.brand):
            raise ValueError("brand must be a list of slugs")
        low, high = self.price_min_cents, self.price_max_cents
        if low is not None and high is not None and low > high:
            raise ValueError("price_min_cents must not exceed price_max_cents")
        if self.sort == "relevance" and self.q is None:
            raise ValueError("sort=relevance requires q")
        self._attributes = _attribute_filters(self.model_extra or {})
        return self


def _attribute_filters(extra: dict[str, object]) -> dict[str, AttributeFilter]:
    collected: dict[str, dict[str, object]] = {}
    for name, raw in extra.items():
        match = _ATTRIBUTE_PARAM.fullmatch(name)
        if match is None:
            raise ValueError("unknown query parameter")
        values = raw if isinstance(raw, list) else [raw]
        if len(values) > MAX_LIST_VALUES or any(
            not isinstance(v, str) or not 0 < len(v) <= MAX_FILTER_VALUE_LENGTH for v in values
        ):
            raise ValueError("invalid attribute filter value")
        key, bound = match.groups()
        entry = collected.setdefault(key, {})
        if bound is None:
            entry["values"] = tuple(dict.fromkeys(values))
        elif len(values) == 1:
            entry["minimum" if bound == "min" else "maximum"] = values[0]
        else:
            raise ValueError("attribute bounds take one value")
    if len(collected) > MAX_ATTRIBUTE_FILTERS:
        raise ValueError(f"at most {MAX_ATTRIBUTE_FILTERS} attribute filters")
    return {key: AttributeFilter.model_validate(entry) for key, entry in collected.items()}


class SearchParams(ProductListParams):
    q: str = Field(min_length=1, max_length=MAX_QUERY_LENGTH, description="Keywords (required).")
