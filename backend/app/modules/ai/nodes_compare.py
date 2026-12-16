"""Graph node for comparisons (FR-AI-005): up to four products, side by side, from the tools."""

from __future__ import annotations

import re

from app.modules.ai import resolve, templates
from app.modules.ai.turn import TurnDeps, TurnState
from app.modules.catalog import MAX_COMPARE

SPLIT = re.compile(r"\b(?:vs\.?|versus|and|with|against)\b|[,/&]|\bor\b", re.IGNORECASE)
LEAD = re.compile(
    r"^\s*(?:please\s+)?(?:compare|comparison of|what(?:'s| is) the difference between"
    r"|difference between|which is better,?)\s*",
    re.IGNORECASE,
)
MAX_PHRASES = 8


def phrases(text: str) -> list[str]:
    """Product-name phrases of a "compare A and B" request (at most `MAX_PHRASES`)."""
    parts = SPLIT.split(LEAD.sub("", text))
    cleaned = [" ".join(re.findall(r"[A-Za-z0-9][\w.-]*", p))[:100] for p in parts]
    return [p for p in cleaned if len(p) >= 2][:MAX_PHRASES]


async def compare(state: TurnState, deps: TurnDeps) -> TurnState:
    text, notices = state["text"], list(state.get("notices", []))
    slugs = [s.slug for s in resolve.referenced(text, state["conversation"].shown)]
    if not slugs:
        for phrase in phrases(text)[:MAX_COMPARE]:
            found = await deps.tools.search(query=phrase, page_size=1)
            slugs += [card.slug for card in found.items]
        if len(phrases(text)) > MAX_COMPARE:
            notices.append(f"I can compare up to {MAX_COMPARE} products at a time.")
    slugs = list(dict.fromkeys(slugs))
    if len(slugs) > MAX_COMPARE:
        slugs = slugs[:MAX_COMPARE]
        notices.append(
            f"I can compare up to {MAX_COMPARE} products at a time; "
            f"showing the first {MAX_COMPARE}."
        )
    result = await deps.tools.compare(slugs) if len(slugs) >= 2 else None
    if result is None:
        return {
            "comparison": None,
            "shown": [],
            "notices": notices,
            "explanation": templates.NOT_ENOUGH_TO_COMPARE,
        }
    return {
        "comparison": result,
        "shown": list(result.products),
        "candidates": {c.slug: c for c in result.products},
        "notices": notices,
        "explanation": templates.comparison_text(result),
    }
