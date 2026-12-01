"""Validated query parameters for product listings (ARCHITECTURE 8).

Unknown parameters are rejected with 422 (`extra="forbid"`). The deepest
reachable result is capped so a request cannot force an expensive offset.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

MAX_PAGE_SIZE = 100
MAX_RESULT_WINDOW = 10_000

ListingSort = Literal["newest", "price_asc", "price_desc", "rating"]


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


class ProductListParams(PageParams):
    category: str | None = Field(
        default=None,
        max_length=80,
        pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$",
        description="Category slug; includes its subcategories.",
    )
    sort: ListingSort = "newest"
