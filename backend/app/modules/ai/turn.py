"""Explicit state and dependencies of one assistant turn (LangGraph state, no checkpointer)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TypedDict

from app.modules.ai.budget import Budget
from app.modules.ai.gateway import CatalogReference, ToolGateway
from app.modules.ai.intent import AttributeConstraint, Intent, IntentKind
from app.modules.ai.llm_runner import LlmRunner
from app.modules.ai.progress import TurnProgress
from app.modules.ai.refusal import RefusalReason
from app.modules.ai.schemas import AssistantIntent, AssistantMode
from app.modules.ai.state import Conversation, StoredIntent
from app.modules.ai.tools.schemas import CompareProductsOutput, ProductCard


@dataclass(frozen=True, slots=True)
class TurnDeps:
    """Everything a node may use. The model is reachable only through `llm`; catalog data
    only through `tools` (the registry); `reference` is read-only category metadata."""

    tools: ToolGateway
    llm: LlmRunner
    reference: CatalogReference
    canary: str
    max_message_chars: int
    progress: TurnProgress | None = None  # set when the turn is streamed (stage labels only)


class TurnState(TypedDict, total=False):
    # input
    text: str  # redacted, sanitized
    card_detected: bool
    secret_detected: bool  # a password, key or token was masked
    private_detected: bool  # strict privacy mode and residual personal-data signals
    budget_hint: Budget | None  # read from the unredacted text, before redaction
    conversation: Conversation
    # understanding
    refusal: RefusalReason | None
    intent: Intent | None
    kind: IntentKind | None
    category: str | None
    budget_cents: int | None
    min_budget_cents: int | None
    brands: list[str]
    brand_names: dict[str, str]  # catalog slug -> name
    exclude_brands: list[str]
    unknown_brands: list[str]
    unsure_brands: list[str]  # near a negative word that could not be read: asked about
    unanswered_brands: list[str]  # asked about last turn; this message did not answer
    kept_limit: bool  # a price in a remark did not replace the limit already set
    no_limit: bool  # the price question was left unanswered for another subject
    dropped_minimum: int | None  # a minimum price asked for with another kind of product
    dropped_brands: list[str]  # asked for with another kind of product, so not carried over
    question: str | None  # ask instead of recommending (unreadable or contradictory request)
    attributes: list[AttributeConstraint]  # trusted: the shopper's sizes and the stored ones
    proposed_attributes: list[AttributeConstraint]  # the model's, applied only with support
    post_filters: list[AttributeConstraint]  # the catalog cannot filter these: checked on specs
    unapplied: list[str]  # requirements that could not be applied (fixed labels)
    prefer_low_price: bool
    cheapest: bool
    exclude: list[str]
    # catalog results (live tool output only)
    categories: list[tuple[str, str]]
    parents: dict[str, str | None]
    candidates: dict[str, ProductCard]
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


def _open_question(hint: Budget | None) -> int | None:
    """The amount a price question is open about, 0 when it names none, None when none is."""
    if hint is None or hint.problem not in ("amount", "direction"):
        return None
    return hint.ask_cents or 0


def stored_intent(kind: IntentKind, state: TurnState) -> StoredIntent:
    """What the next turn's follow-up builds on."""
    return StoredIntent(
        kind=kind,
        category=state.get("category"),
        budget_cents=state.get("budget_cents"),
        min_budget_cents=state.get("min_budget_cents"),
        brands=state.get("brands", []),
        exclude_brands=state.get("exclude_brands", []),
        asked_brands=state.get("unsure_brands", [])[:5],
        asked_price_cents=_open_question(state.get("budget_hint")),
        attributes=state.get("attributes", []),
    )
