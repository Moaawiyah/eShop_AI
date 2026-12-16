"""Wire schemas of the generic external source protocol (untrusted input, strict).

A source serves paged JSON: `{"items": [...], "next_cursor": "<token>" | null}` from a
products endpoint and a prices endpoint. Unknown fields, wrong types (a float or boolean
price, a numeric string) and oversized pages are rejected, never coerced. Mapping to the
port records (`ProductRecord`, `PriceRecord`) happens in `to_record`.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr, StringConstraints

from app.integrations.product_data.models import PriceRecord, ProductRecord

MAX_PAGE_ITEMS = 200
Cursor = Annotated[StrictStr, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,100}$")]


class _Wire(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True, str_strip_whitespace=True)


class WireProduct(_Wire):
    id: StrictStr = Field(min_length=1, max_length=100)
    name: StrictStr = Field(min_length=1, max_length=300)
    brand: StrictStr = Field(min_length=1, max_length=100)
    category: StrictStr = Field(min_length=1, max_length=100)
    price_cents: StrictInt = Field(ge=0, le=100_000_000)
    description: StrictStr = Field(default="", max_length=5000)
    sku: StrictStr | None = Field(default=None, max_length=100)
    gtin: StrictStr | None = Field(default=None, max_length=14)
    mpn: StrictStr | None = Field(default=None, max_length=100)
    image_url: StrictStr | None = Field(default=None, max_length=2000)

    def to_record(self) -> ProductRecord:
        data = self.model_dump(exclude={"id"})
        return ProductRecord(external_id=self.id, **data)


class WirePrice(_Wire):
    id: StrictStr = Field(min_length=1, max_length=100)
    price_cents: StrictInt = Field(ge=0, le=100_000_000)
    observed_at: datetime | None = None

    def to_record(self) -> PriceRecord:
        return PriceRecord(external_id=self.id, price_cents=self.price_cents,
                           observed_at=self.observed_at)  # fmt: skip


class ProductPage(_Wire):
    items: list[WireProduct] = Field(max_length=MAX_PAGE_ITEMS)
    next_cursor: Cursor | None = None


class PricePage(_Wire):
    items: list[WirePrice] = Field(max_length=MAX_PAGE_ITEMS)
    next_cursor: Cursor | None = None
