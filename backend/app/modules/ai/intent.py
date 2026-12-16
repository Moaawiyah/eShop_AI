"""Structured model output: the only thing the model returns (ADR-0020, ADR-0022).

`Intent` and `Explanation` are validated by Pydantic in the LLM port (one retry, then
`InvalidModelOutput`). Everything in them is still a proposal: `resolve.py` checks every
filter against the live catalog and the user's own words before it is used.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

MAX_BUDGET_CENTS = 100_000_000
Slug = Annotated[
    str, StringConstraints(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$", min_length=1, max_length=80)
]
AttributeKey = Annotated[
    str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,62}$", min_length=1, max_length=63)
]
Keyword = Annotated[
    str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9-]{1,39}$", min_length=2, max_length=40)
]


class IntentKind(StrEnum):
    RECOMMEND = "recommend"
    COMPARE = "compare"
    EXPLAIN_SPEC = "explain_spec"
    REFUSE = "refuse"


class AttributeConstraint(BaseModel):
    """A mandatory attribute filter (for example `ram_gb` at least 16)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    key: AttributeKey
    minimum: float | None = Field(default=None, ge=0, le=1_000_000)
    maximum: float | None = Field(default=None, ge=0, le=1_000_000)
    values: list[Annotated[str, StringConstraints(min_length=1, max_length=60)]] = Field(
        default_factory=list, max_length=5
    )


class Intent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: IntentKind
    budget_cents: int | None = Field(default=None, ge=1, le=MAX_BUDGET_CENTS)
    category: Slug | None = None
    brands: list[Slug] = Field(default_factory=list, max_length=3)
    attributes: list[AttributeConstraint] = Field(default_factory=list, max_length=3)
    keywords: list[Keyword] = Field(default_factory=list, max_length=8)


class ProductReason(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slug: Slug
    reason: str = Field(min_length=1, max_length=160)


class Explanation(BaseModel):
    """Plain text only; validated again by `grounding` before anything is displayed."""

    model_config = ConfigDict(extra="forbid")

    explanation: str = Field(min_length=1, max_length=900)
    reasons: list[ProductReason] = Field(default_factory=list, max_length=6)
