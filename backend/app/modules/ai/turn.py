"""Explicit state and dependencies of one assistant turn (LangGraph state, no checkpointer)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TypedDict

from app.modules.ai.gateway import CatalogReference, ToolGateway
from app.modules.ai.intent import AttributeConstraint, Intent, IntentKind
from app.modules.ai.llm_runner import LlmRunner
from app.modules.ai.progress import TurnProgress
from app.modules.ai.refusal import RefusalReason
from app.modules.ai.schemas import AssistantIntent, AssistantMode
from app.modules.ai.state import Conversation
from app.modules.ai.tools.schemas import CompareProductsOutput, ProductCard, ProductDetailOutput


@dataclass(frozen=True, slots=True)
class TurnDeps:
    """Everything a node may use. The model is reachable only through `llm`; catalog data
    only through `tools` (the registry); `reference` is read-only category metadata."""

    tools: ToolGateway
    llm: LlmRunner
    reference: CatalogReference
    canary: str
    max_message_chars: int
    ratings: bool = True  # False in the `realworld` catalog profile: never sort by rating
    verified: bool = False  # `realworld`: genuine products, so names are looked up exactly
    progress: TurnProgress | None = None  # set when the turn is streamed (stage labels only)


class TurnState(TypedDict, total=False):
    # input
    text: str  # redacted, sanitized
    card_detected: bool
    private_detected: bool  # strict privacy mode and residual personal-data signals
    budget_hint: int | None  # read from the unredacted text, before redaction
    conversation: Conversation
    # understanding
    refusal: RefusalReason | None
    intent: Intent | None
    kind: IntentKind | None
    category: str | None
    budget_cents: int | None
    brands: list[str]
    attributes: list[AttributeConstraint]  # trusted: the shopper's sizes and the stored ones
    proposed_attributes: list[AttributeConstraint]  # the model's, applied only with support
    post_filters: list[AttributeConstraint]  # the catalog cannot filter these: checked on specs
    unapplied: list[str]  # requirements that could not be applied (fixed labels)
    prefer_low_price: bool
    exclude: list[str]
    # catalog results (live tool output only)
    categories: list[tuple[str, str]]
    candidates: dict[str, ProductCard]
    named: list[ProductCard]  # products the shopper named (`realworld` only)
    named_detail: ProductDetailOutput | None  # set when exactly one product is meant
    price_min_cents: int | None
    exclude_brands: list[str]
    brand_names: dict[str, str]  # slug -> name, for the reply
    ruled_out: bool
    line: tuple[str, list[str]] | None  # a product line ("iPhone") and its slugs
    applied: list[str] | None  # what the search applied, named to the shopper (`realworld`)
    highest_price: bool  # "the most expensive ..."
    model_missing: bool  # an exact model was named and the catalog does not have it
    restated: bool  # code changed the intent, so the model's own summary would not fit
    by_relevance: bool  # candidates are in search order, which the ranking keeps
    shown: list[ProductCard]
    comparison: CompareProductsOutput | None
    # text
    explanation: str | None
    model_text: bool  # the explanation came from the model and must be validated
    reasons: dict[str, str]
    notices: list[str]
    # result
    mode: AssistantMode
    intent_label: AssistantIntent
    message: str
    suggestions: list[str]
