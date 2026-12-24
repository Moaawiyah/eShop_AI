"""Graph nodes that understand the request: guard and parse_intent."""

from __future__ import annotations

from app.modules.ai import prompts, resolve
from app.modules.ai.intent import Intent, IntentKind
from app.modules.ai.refusal import RefusalReason, asks_for_reviews, asks_for_service, classify
from app.modules.ai.state import Conversation
from app.modules.ai.turn import TurnDeps, TurnState


async def guard(state: TurnState, deps: TurnDeps) -> TurnState:
    """Deterministic refusal before any model call (account, order, payment, admin, stock
    counts, instruction override, off-topic, card numbers)."""
    if state.get("card_detected"):
        return {"refusal": RefusalReason.CARD_NUMBER}
    if state.get("private_detected"):  # strict privacy: nothing reaches a model
        return {"refusal": RefusalReason.PRIVATE_DETAILS}
    reason = classify(state["text"])
    if reason is None and deps.verified and asks_for_reviews(state["text"]):
        reason = RefusalReason.NO_REVIEWS
    if reason is None and deps.verified and asks_for_service(state["text"]):
        reason = RefusalReason.NO_SERVICE
    return {"refusal": reason}


def merge_with_history(
    intent: Intent, text: str, conversation: Conversation, budget_hint: int | None = None
) -> TurnState:
    """Combine the model's proposal with the shopper's own words and the stored state.

    * the budget is only what the shopper wrote (or a "cheaper" refinement of the previous one);
    * brands must be named by the shopper; attribute hints come from the text;
    * a follow-up ("cheaper", "more RAM", "with 16 GB") inherits category, budget, brands and
      attributes from the previous turn."""
    previous = conversation.last_intent
    refinement = previous is not None and resolve.is_refinement(text)
    budget = budget_hint if budget_hint is not None else resolve.money_cents(text)
    exclude: list[str] = []
    if budget is None and refinement and previous is not None:
        budget = previous.budget_cents
    if refinement and resolve.wants_cheaper(text) and conversation.shown:
        cheaper_than = max(s.price_cents for s in conversation.shown) - 1
        budget = min(budget, cheaper_than) if budget else cheaper_than
        exclude = [s.slug for s in conversation.shown]
    inherited = previous.attributes if refinement and previous else []
    hints = resolve.attribute_hints(text)
    attributes = resolve.merge_attributes(
        inherited, hints, resolve.raise_minimum(text, inherited)
    )  # trusted; the model's proposals are checked against the category schema in `search`
    brands = resolve.brands_in_text(intent.brands, text) or (
        previous.brands if refinement and previous else []
    )
    category = intent.category or (previous.category if refinement and previous else None)
    return {
        "intent": intent,
        "kind": intent.kind,
        "category": category,
        "budget_cents": budget,
        "brands": brands,
        "attributes": attributes,
        "proposed_attributes": list(intent.attributes),
        "exclude": exclude,
        "prefer_low_price": resolve.wants_cheaper(text),
    }


async def parse_intent(state: TurnState, deps: TurnDeps) -> TurnState:
    """One structured model call (validated, one retry in the port, then degraded)."""
    conversation = state["conversation"]
    system = prompts.INTENT_SYSTEM.format(canary=deps.canary)
    messages = prompts.history_messages(conversation.exchanges, state["text"])
    intent = await deps.llm.structured(Intent, system, messages)
    update = merge_with_history(intent, state["text"], conversation, state.get("budget_hint"))
    if intent.kind is IntentKind.REFUSE:
        update["refusal"] = RefusalReason.UNSUPPORTED
    return update
