"""The verified-product manifest (SHOP-128, FR-IMP-026, FR-IMP-027, FR-IMP-030).

One directory of JSON files, each `{"schema": "realworld-catalog/1", "records": [...]}`. Loading
enforces what makes a record "verified": a named source, an https page and a quote for every
value, a quote that states the value, a known licence and a review note for a photograph, and one
record per distinct model (`brand` + `model`), so colours, capacities or regional codes cannot
inflate the catalog.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    ValidationError,
    field_serializer,
    field_validator,
    model_validator,
)

from app.integrations.product_data.realworld.evidence import quote_states
from app.integrations.product_data.realworld.licences import LICENCES

SCHEMA = "realworld-catalog/1"
Url = Annotated[str, Field(pattern=r"^https://[^\s\"'<>\\]+$", max_length=1000)]
Text = Annotated[str, Field(min_length=1, max_length=300)]


class ManifestError(ValueError):
    """The manifest breaks a rule; the message names the record and the rule."""


class Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", str_strip_whitespace=True)


class Source(Frozen):
    name: Annotated[str, Field(min_length=1, max_length=120)]
    url: Url
    verified_on: date


class Fact(Frozen):
    value: StrictBool | Decimal | Text
    source_url: Url
    quote: Annotated[str, Field(min_length=1, max_length=600)]
    note: Annotated[str, Field(min_length=1, max_length=400)] | None = None

    @field_validator("value", mode="before")
    @classmethod
    def _exact_numbers(cls, value: object) -> object:
        return (
            Decimal(str(value))
            if isinstance(value, float | int) and value is not True and (value is not False)
            else value
        )

    @field_serializer("value", when_used="json")
    def _json_number(self, value: bool | Decimal | str) -> bool | int | float | str:
        """JSON numbers, not text; a short decimal survives the round trip through `repr`."""
        if not isinstance(value, Decimal):
            return value
        return int(value) if value == value.to_integral_value() else float(value)

    @model_validator(mode="after")
    def _quote_supports_the_value(self) -> Fact:
        if self.note is None and not quote_states(self.value, self.quote):
            raise ValueError("the quote does not state the value; explain it in `note`")
        return self


class Photograph(Frozen):
    url: Url
    page_url: Url
    license: str
    author: Annotated[str, Field(min_length=1, max_length=200)]
    reviewed_on: date
    review: Annotated[str, Field(min_length=10, max_length=500)]  # why it is this exact model

    @field_validator("license")
    @classmethod
    def _known_licence(cls, value: str) -> str:
        if value not in LICENCES:
            raise ValueError("licence is not permitted")
        return value


class VerifiedProduct(Frozen):
    external_id: Annotated[str, Field(pattern=r"^rw-[a-z0-9]+(-[a-z0-9]+)*$", max_length=90)]
    brand: Annotated[str, Field(min_length=1, max_length=80)]
    model: Annotated[str, Field(min_length=1, max_length=160)]  # the distinct commercial model
    name: Annotated[str, Field(min_length=3, max_length=200)]
    category: Annotated[str, Field(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$", max_length=80)]
    description: Annotated[str, Field(min_length=20, max_length=2000)]
    source: Source
    specs: dict[str, Fact]
    mpn: Annotated[str, Field(min_length=1, max_length=100)] | None = None
    gtin: Annotated[str, Field(pattern=r"^[0-9]{8,14}$")] | None = None
    photograph: Photograph | None = None
    # Position in the simulated price band; from the facts when absent.
    price_tier: Annotated[int, Field(ge=1, le=5)] | None = None

    @field_validator("specs")
    @classmethod
    def _has_facts(cls, value: dict[str, Fact]) -> dict[str, Fact]:
        if not value:
            raise ValueError("a product needs at least one verified specification")
        return value

    @property
    def model_key(self) -> tuple[str, str]:
        return _key(self.brand), _key(self.model)


class _File(Frozen):
    schema_name: Literal["realworld-catalog/1"] = Field(alias="schema")
    records: tuple[VerifiedProduct, ...]


@dataclass(frozen=True, slots=True)
class Manifest:
    products: tuple[VerifiedProduct, ...]

    @property
    def with_photograph(self) -> int:
        return sum(1 for p in self.products if p.photograph is not None)


def _key(text: str) -> str:
    return re.sub(r"[^a-z0-9+]+", "", text.casefold())


def _reject_repeats(products: Sequence[VerifiedProduct]) -> None:
    def check(label: str, pairs: Iterable[tuple[object, str]]) -> None:
        seen: dict[object, str] = {}
        for key, external_id in pairs:
            if key in seen:
                raise ManifestError(f"{external_id}: same {label} as {seen[key]}")
            seen[key] = external_id

    check("external_id", ((p.external_id, p.external_id) for p in products))
    check("brand and model", ((p.model_key, p.external_id) for p in products))
    check("GTIN", ((p.gtin.zfill(14), p.external_id) for p in products if p.gtin))
    check("photograph", ((p.photograph.url, p.external_id) for p in products if p.photograph))


def parse_file(name: str, text: str) -> tuple[VerifiedProduct, ...]:
    try:
        return _File.model_validate(json.loads(text, parse_float=Decimal)).records
    except ValidationError as error:
        first = error.errors()[0]
        where = ".".join(str(part) for part in first["loc"])
        raise ManifestError(f"{name}: {where}: {first['msg']}") from None
    except ValueError:
        raise ManifestError(f"{name}: not valid JSON") from None


def load_manifest(directory: Path) -> Manifest:
    """Every `*.json` of `directory` in name order, checked as one catalog."""
    files = sorted(directory.glob("*.json"))
    if not files:
        raise ManifestError(f"no manifest files in {directory}")
    products = tuple(
        product for file in files for product in parse_file(file.name, file.read_text("utf-8"))
    )
    _reject_repeats(products)
    return Manifest(products)
