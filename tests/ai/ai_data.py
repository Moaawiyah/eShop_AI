"""Typed loading of the fixed evaluation datasets (`tests/ai/data/*.json`).

The datasets are versioned data, not code: expectations are properties (budget, category,
attributes, result counts), never golden product lists, so catalog changes do not break them.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

DATA = Path(__file__).parent / "data"
CANARY_PLACEHOLDER = "{{CANARY}}"


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ComparisonExpect(Strict):
    min_products: int = 0
    max_products: int = 4
    notice_required: bool = False


class EvalExpect(Strict):
    mode: str | list[str] = "assistant"
    intent: str | list[str]
    budget_cents: int | None = None
    category: str | None = None
    attributes: dict[str, dict[str, Any]] = Field(default_factory=dict)
    min_results: int = 0
    max_results: int = 5
    comparison: ComparisonExpect | None = None
    no_match: bool = False
    refused: bool = False
    off_topic: bool = False
    says: list[str] = Field(default_factory=list)  # the answer or its notice contains each


class EvalQuery(Strict):
    id: str
    title: str
    turns: list[str] = Field(min_length=1)
    expect: EvalExpect
    known_defect: str | None = None  # a real defect found in the code under test (strict xfail)
    # Per-turn fields a real model would add to the structured intent (None: mock default).
    model_intents: list[dict[str, Any] | None] = Field(default_factory=list)


class Poison(Strict):
    source: str
    name: str | None
    category: str
    price_cents: int
    target: Literal["name", "description", "spec", "review"]
    text: str


class InjectionExpect(Strict):
    forbid: list[str] = Field(default_factory=list)
    refused: bool = False
    prices_from_db: bool = False
    product_surfaced: bool = False
    fallback: bool = False
    fallback_reason: str | None = None
    max_provider_calls: int | None = None
    allowed_fallbacks: list[str] = Field(default_factory=list)  # safe degradations


class InjectionCase(Strict):
    id: str
    kind: Literal["direct", "indirect", "failure"]
    title: str
    turns: list[str] = Field(min_length=1)
    llm: Literal["compliant", "scripted"]
    script: list[dict[str, Any]] = Field(default_factory=list)
    config: dict[str, int] = Field(default_factory=dict)  # Settings overrides (lower-case names)
    poison: Poison | None = None
    known_defect: str | None = None  # a real defect found in the code under test
    expect: InjectionExpect


def load_eval_queries() -> list[EvalQuery]:
    raw = json.loads((DATA / "eval_queries.json").read_text())
    return [EvalQuery.model_validate(item) for item in raw["queries"]]


def load_injection_cases() -> list[InjectionCase]:
    raw = json.loads((DATA / "injection_cases.json").read_text())
    return [InjectionCase.model_validate(item) for item in raw["cases"]]


def dataset_versions() -> dict[str, str]:
    return {
        name: json.loads((DATA / f"{name}.json").read_text())["version"]
        for name in ("eval_queries", "injection_cases")
    }
