"""Graph nodes that produce text: explain, explain_spec, refuse, clarify and no_match."""

from __future__ import annotations

from app.integrations.llm.models import LlmMessage
from app.modules.ai import glossary, prompts, templates
from app.modules.ai.errors import AssistantDegraded
from app.modules.ai.intent import Explanation
from app.modules.ai.refusal import REFUSAL_TEXT, RefusalReason
from app.modules.ai.turn import TurnDeps, TurnState


async def explain(state: TurnState, deps: TurnDeps) -> TurnState:
    """Ask the model for a summary and per-product reasons (data only: the shown products).
    If the provider is unavailable, the cards are still shown with a template (grounded)."""
    shown = state["shown"]
    system = prompts.EXPLAIN_SYSTEM.format(canary=deps.canary)
    message = LlmMessage(role="user", content=prompts.product_data(state["text"], shown))
    try:
        result = await deps.llm.structured(Explanation, system, [message])
    except AssistantDegraded:
        return {"explanation": None, "model_text": False}
    return {
        "explanation": result.explanation,
        "reasons": {r.slug: r.reason for r in result.reasons},
        "model_text": True,
    }


async def explain_spec(state: TurnState, deps: TurnDeps) -> TurnState:
    """Static glossary first (no model call); the model only when the term is unknown."""
    entry = glossary.lookup(state["text"])
    if entry is not None:
        return {"explanation": entry[1], "model_text": False, "shown": []}
    system = prompts.SPEC_SYSTEM.format(canary=deps.canary)
    message = LlmMessage(role="user", content=prompts.clean(state["text"], 600))
    try:
        result = await deps.llm.structured(Explanation, system, [message])
    except AssistantDegraded:
        return {"explanation": templates.SPEC_UNKNOWN, "model_text": False, "shown": []}
    return {"explanation": result.explanation, "model_text": True, "shown": []}


async def refuse(state: TurnState, deps: TurnDeps) -> TurnState:
    reason = state.get("refusal") or RefusalReason.UNSUPPORTED
    return {
        "mode": "refusal",
        "intent_label": "refuse",
        "message": REFUSAL_TEXT[reason],
        "shown": [],
        "comparison": None,
        "suggestions": ["Recommend a laptop under $1,000", "What is a refresh rate?"],
    }


async def clarify(state: TurnState, deps: TurnDeps) -> TurnState:
    """A fixed question instead of a recommendation (unreadable or contradictory request)."""
    return {
        "explanation": state.get("question"),
        "model_text": False,
        "shown": [],
        "comparison": None,
    }


async def no_match(state: TurnState, deps: TurnDeps) -> TurnState:
    """Nothing suitable (FR-AI-008): say so plainly. A comparison without two products says
    what is needed instead."""
    return {
        "mode": "no_match",
        "message": state.get("explanation")
        or templates.no_match_text(state.get("min_budget_cents")),
        "shown": [],
        "comparison": None,
        "suggestions": templates.NO_MATCH_SUGGESTIONS,
    }
