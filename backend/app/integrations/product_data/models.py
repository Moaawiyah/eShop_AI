"""Typed records exchanged through the `product_data` port.

Records are untrusted input: text is plain data (never HTML or instructions) and is
validated and bounded here; business validation and upsert are SHOP-055's job.
Money is integer USD cents.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

JsonScalar = str | int | float | bool | None
SourceFormat = Literal["csv", "json"]


class ProductRecord(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", str_strip_whitespace=True)

    external_id: str = Field(min_length=1, max_length=100)
    name: str = Field(min_length=1, max_length=300)
    brand: str = Field(min_length=1, max_length=100)
    category: str = Field(min_length=1, max_length=100)
    price_cents: int = Field(ge=0, le=100_000_000)
    description: str = Field(default="", max_length=5000)
    sku: str | None = Field(default=None, max_length=100)
    gtin: str | None = Field(default=None, max_length=14)
    mpn: str | None = Field(default=None, max_length=100)
    image_url: str | None = Field(default=None, max_length=2000)


class PriceRecord(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", str_strip_whitespace=True)

    external_id: str = Field(min_length=1, max_length=100)
    price_cents: int = Field(ge=0, le=100_000_000)
    observed_at: datetime | None = None
    simulated: bool = False


class RawRow(BaseModel):
    """One parsed file row. CSV: `row_number` is the spreadsheet row (header = 1).
    JSON: the 1-based index of the record in the array."""

    model_config = ConfigDict(frozen=True)

    row_number: int = Field(ge=1)
    values: dict[str, JsonScalar | list[JsonScalar]]


class RowError(BaseModel):
    model_config = ConfigDict(frozen=True)

    row_number: int
    message: str


class ParsedFile(BaseModel):
    """Generic parse result: structurally valid rows plus structural row errors."""

    model_config = ConfigDict(frozen=True)

    format: SourceFormat
    rows: list[RawRow]
    errors: list[RowError] = Field(default_factory=list)
