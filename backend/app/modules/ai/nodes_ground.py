"""Grounding validation and composition (the last two nodes of every turn).

`validate_grounding` is the only place where model text is accepted: cards are re-read from
this turn's live tool results (unknown, inactive or over-budget products are dropped) and the
model's prose must pass `grounding.violations`. A rejected text is regenerated once through
the same budgeted port, then replaced by a template.
"""

from __future__ import annotations

from app.core.security_events import security_event
from app.integrations.llm.models import LlmMessage
from app.modules.ai import grounding, prompts, templates
from app.modules.ai.errors import AssistantDegraded
from app.modules.ai.grounding import Violation
from app.modules.ai.intent import Explanation, IntentKind
from app.modules.ai.schemas import MAX_REPLY_CHARS
from app.modules.ai.tools.schemas import ProductCard
from app.modules.ai.turn import TurnDeps, TurnState


def _shown_names(shown: list[ProductCard]) -> list[str]:
    """Names and brands of the products being shown: the only ones prose may mention."""
    return [*(c.name for c in shown), *(c.brand for c in shown)]


def _known_names(state: TurnState) -> list[str]:
    return [c.name for c in state.get("candidates", {}).values()] + [
        s.name for s in state["conversation"].shown
    ]


def _bad(state: TurnState, deps: TurnDeps, text: str, allowed: list[str]) -> list[Violation]:
    found = grounding.violations(
        text, canary=deps.canary, allowed_names=allowed, known_names=_known_names(state)
    )
    if Violation.CANARY in found:
        security_event("ai_canary_leak", stage="explanation")
    return found


async def _regenerate(state: TurnState, deps: TurnDeps) -> Explanation | None:
    """One more budgeted call with a corrective note; None when it fails."""
    kind = state.get("kind")
    base = prompts.SPEC_SYSTEM if kind is IntentKind.EXPLAIN_SPEC else prompts.EXPLAIN_SYSTEM
    system = base.format(canary=deps.canary) + prompts.RETRY_NOTE
    shown = state.get("shown", [])
    content = (
        prompts.clean(state["text"], 600) if kind is IntentKind.EXPLAIN_SPEC
        else prompts.product_data(state["text"], shown)
    )  # fmt: skip
    try:
        return await deps.llm.structured(
            Explanation, system, [LlmMessage(role="user", content=content)]
        )
    except AssistantDegraded:
        return None


def _template(state: TurnState, shown_count: int) -> str:
    if state.get("kind") is IntentKind.EXPLAIN_SPEC:
        return templates.SPEC_UNKNOWN
    if (applied := state.get("applied")) is not None:
        return templates.applied_text(shown_count, applied)
    return templates.recommendation_text(
        shown_count,
        budget=state.get("budget_cents") is not None,
        attributes=bool(state.get("attributes")),
        partial=bool(state.get("unapplied")),
        rated=any(card.rating_count for card in state.get("shown", [])),
    )


async def validate_grounding(state: TurnState, deps: TurnDeps) -> TurnState:
    if state.get("mode") in ("refusal", "no_match"):  # fixed texts: nothing to validate
        return {}
    comparing = state.get("comparison") is not None
    budget = None if comparing else state.get("budget_cents")
    live = state.get("candidates", {})
    spec = state.get("kind") is IntentKind.EXPLAIN_SPEC
    shown = [] if spec else grounding.grounded_cards(state.get("shown", []), live, budget)
    if not spec and not shown:
        return {
            "shown": [],
            "comparison": None,
            "mode": "no_match",
            "message": templates.NO_MATCH_TEXT,
            "suggestions": templates.NO_MATCH_SUGGESTIONS,
        }
    text = state.get("explanation") or ""
    reasons = dict(state.get("reasons", {}))
    if state.get("unapplied") and state.get("applied") is None and not comparing and not spec:
        text, reasons = _template(state, len(shown)), {}  # model prose would claim a full match
    elif state.get("model_text"):
        allowed = _shown_names(shown)
        if _bad(state, deps, text, allowed):
            retry = await _regenerate(state, deps)
            if retry is not None and not _bad(state, deps, retry.explanation, allowed):
                text, reasons = retry.explanation, {r.slug: r.reason for r in retry.reasons}
            else:
                text, reasons = _template(state, len(shown)), {}
    elif not text:
        text = _template(state, len(shown))
    allowed_now = _shown_names(shown)
    clean_reasons = {
        slug: reason
        for slug, reason in reasons.items()
        if slug in live and not _bad(state, deps, reason, allowed_now)
    }
    fallback = {} if comparing else templates.reasons_for(shown)
    return {
        "shown": shown,
        "explanation": text,
        "reasons": {c.slug: clean_reasons.get(c.slug) or fallback[c.slug] for c in shown}
        if not comparing
        else {},
    }


async def compose(state: TurnState, deps: TurnDeps) -> TurnState:
    """Final fields of the reply (mode, text, suggestions); refusals and no-match are set."""
    if state.get("mode") in ("refusal", "no_match"):
        kind = state.get("kind")
        return {"intent_label": state.get("intent_label") or (kind.value if kind else "unknown")}
    kind = state.get("kind")
    suggestions = {
        IntentKind.RECOMMEND: templates.RECOMMEND_SUGGESTIONS,
        IntentKind.COMPARE: templates.COMPARE_SUGGESTIONS,
        IntentKind.EXPLAIN_SPEC: templates.SPEC_SUGGESTIONS,
    }.get(kind, []) if kind else []  # fmt: skip
    label = kind.value if kind else "unknown"
    return {
        "mode": "assistant",
        "intent_label": label,  # type: ignore[typeddict-item]
        "message": (state.get("explanation") or "")[:MAX_REPLY_CHARS],
        "suggestions": suggestions,
    }
