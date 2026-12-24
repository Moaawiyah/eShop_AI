"""Graph node for comparisons (FR-AI-005): up to four products, side by side, from the tools."""

from __future__ import annotations

import re

from app.modules.ai import named, nodes_named, resolve, templates
from app.modules.ai.tools.schemas import CompareProductsOutput
from app.modules.ai.turn import TurnDeps, TurnState
from app.modules.catalog import MAX_COMPARE

SPLIT = re.compile(r"\b(?:vs\.?|versus|and|with|against)\b|[,/&]|\bor\b", re.IGNORECASE)
LEAD = re.compile(
    r"^\s*(?:please\s+)?(?:compare|comparison of|what(?:'s| is) the difference between"
    r"|difference between|which is better,?)\s*",
    re.IGNORECASE,
)
MAX_PHRASES = 8
THESE_WITH = re.compile(r"\b(?:these|those|them)(?: \w+)? (?:with|to|and|against|vs)\b", re.I)


def phrases(text: str) -> list[str]:
    """Product-name phrases of a "compare A and B" request (at most `MAX_PHRASES`)."""
    parts = SPLIT.split(LEAD.sub("", text))
    cleaned = [" ".join(re.findall(r"[A-Za-z0-9][\w.-]*", p))[:100] for p in parts]
    return [p for p in cleaned if len(p) >= 2][:MAX_PHRASES]


def _recorded_differences(result: CompareProductsOutput) -> CompareProductsOutput:
    """`differs` only between recorded values: a value the sources omit is unknown."""
    rows = [
        row.model_copy(update={"differs": len({c.display for c in row.cells if c}) > 1})
        for row in result.rows
    ]
    return result.model_copy(update={"rows": rows})


async def compare(state: TurnState, deps: TurnDeps) -> TurnState:
    text, notices = state["text"], list(state.get("notices", []))
    slugs = [s.slug for s in resolve.referenced(text, state["conversation"].shown)]
    missing = False
    if deps.verified:  # genuine names: those products, never similar ones
        known = await deps.reference.product_names()
        names, missing = named.identify_all(text, known, MAX_COMPARE + 1)
        if names and not nodes_named.POINTS.search(text) and not THESE_WITH.search(text):
            slugs = []  # "Compare these: A and B" names its products itself
        pointed = [slug for slug in slugs if slug not in {name.slug for name in names}]
        if names and len(pointed) + len(names) > MAX_COMPARE:  # the named ones are kept
            pointed = pointed[: max(MAX_COMPARE - len(names), 0)]
            notices.append(f"I can compare up to {MAX_COMPARE} products at a time.")
        slugs = [*pointed, *(name.slug for name in names)]  # "the first one with the Strider 7"
        shown = state["conversation"].shown
        if (
            not pointed and len(shown) == 1 and nodes_named.IT.search(text)
        ):  # "compare it with the Strider 7"
            slugs.insert(0, shown[0].slug)
        if missing:
            notices.append(templates.COMPARE_MISSING_NOTICE)
    elif not slugs:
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
    if deps.verified and len(slugs) == 1:  # show the one that exists
        detail = await nodes_named.product(deps.tools, slugs[0])
        if detail is not None:
            card = nodes_named.card_of(detail)
            return {"named": [card], "named_detail": detail, "notices": notices}
    if result is None:
        return {
            "comparison": None,
            "shown": [],
            "notices": notices,
            "explanation": templates.NOT_ENOUGH_TO_COMPARE,
        }
    if deps.verified:
        result = _recorded_differences(result)
    return {
        "comparison": result,
        "shown": list(result.products),
        "candidates": {c.slug: c for c in result.products},
        "notices": notices,
        "explanation": templates.verified_comparison_text(result)
        if deps.verified
        else templates.comparison_text(result),
    }
