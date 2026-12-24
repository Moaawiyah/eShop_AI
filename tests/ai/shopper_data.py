"""Typed loading of the held-out shopper question set (`data/shopper/`, finding m6-10).

The labels were written from the PRD and the catalog before any run and before anyone read the
parser. They are frozen: `FROZEN_SHA256` covers both files byte for byte. A label is corrected
only when it is factually wrong, with an entry in `data/shopper/CHANGELOG.md`.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Literal

from pydantic import Field

from ai_data import Strict

SHOPPER = Path(__file__).parent / "data" / "shopper"
FILES = ("shopper_held_out.json", "shopper_visible.json")
FROZEN_SHA256 = "b6fe5549baebafa842faa12430ae05057b66f09c1435f7cbd51c7a4bb5d2886f"

Outcome = Literal[
    "recommend", "no_match", "compare", "compare_partial", "refuse", "search_failed", "clarify"
]


class Budget(Strict):
    min_cents: int | None
    max_cents: int | None
    # Inclusive bounds for the reply's `budget_cents`; "any" where the PRD does not settle it.
    reported: tuple[int, int] | Literal["any"]


class SpecNeed(Strict):
    key: str
    op: Literal["eq", "gt", "gte", "lt", "lte", "prefix"]
    value: bool | float | str


class Need(Strict):
    need: str
    terms: list[str] = Field(min_length=1)


class Reportable(Strict):
    key: str
    terms: list[str] = Field(min_length=1)


class Label(Strict):
    category: str | None
    budget: Budget | None
    brands_include: list[str]
    brands_exclude: list[str]
    unknown_brands: list[str]
    specs: list[SpecNeed]
    may_report_unsupported: list[Reportable]  # the products meet the need OR the reply says so
    must_report: list[Need]  # the store cannot check it: the reply has to say so
    outcome: Outcome
    also_accept: list[Outcome]
    clarify_ok: bool
    named_slugs: list[str]
    missing_products: list[Need]
    prd_open: str | None = None  # the PRD does not settle this point; what the label assumes
    cheaper_than_previous: bool = False
    secret: str | None = None
    fault: Literal["search_timeout"] | None = None


class ShopperCase(Strict):
    id: str
    group: str
    turns: list[str] = Field(min_length=1)
    label: Label
    held_out: bool = False  # set from the file the case is in


def load_shopper_cases(*, held_out: bool) -> list[ShopperCase]:
    raw = json.loads((SHOPPER / FILES[0 if held_out else 1]).read_text("utf-8"))
    assert raw["held_out"] is held_out
    return [ShopperCase.model_validate({**item, "held_out": held_out}) for item in raw["cases"]]


def labels_sha256() -> str:
    return hashlib.sha256(b"".join((SHOPPER / name).read_bytes() for name in FILES)).hexdigest()
