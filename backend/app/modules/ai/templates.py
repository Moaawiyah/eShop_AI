"""Deterministic replacement texts, reasons and suggestions: no model, no prices, no names.

Used when the model's text fails grounding validation or the model is unavailable for the
explanation step. Everything here is built from live card data (ratings, availability) and
the shopper's own constraints.
"""

from __future__ import annotations

from collections.abc import Sequence

from app.modules.ai.tools.schemas import CompareProductsOutput, ProductCard

NO_MATCH_TEXT = (
    "I could not find an active product in this catalog that meets all of your requirements."
)
NO_MATCH_SUGGESTIONS = ["Raise the budget", "Remove a requirement", "Show laptops"]
RECOMMEND_SUGGESTIONS = ["Show cheaper options", "Compare the first two", "What is RAM?"]
COMPARE_SUGGESTIONS = ["Show cheaper options", "What is a refresh rate?"]
SPEC_SUGGESTIONS = ["Recommend a laptop under $1,000", "What is an SSD?"]
SPEC_UNKNOWN = (
    "I do not have a reliable explanation for that term. Try asking about a specification such "
    "as RAM, SSD, refresh rate or resolution."
)
NOT_ENOUGH_TO_COMPARE = (
    "I need at least two products to compare. Name them, or ask me to compare the products I "
    "just showed."
)


def plural(count: int, singular: str, plural_form: str | None = None) -> str:
    """English noun agreement: only a count of exactly one takes the singular."""
    return singular if count == 1 else plural_form or f"{singular}s"


def recommendation_text(
    count: int, *, budget: bool, attributes: bool, partial: bool = False
) -> str:
    noun = plural(count, "product")
    verb = "fits" if count == 1 else "fit"
    if partial:  # some requirement could not be applied: never claim a full match
        return (
            f"I found {count} {noun} that {verb} the requirements I could apply"
            f"{' and your budget' if budget else ''}. "
            "Check the note below for what I could not apply. "
            "They are ranked by rating and availability."
        )
    extras = (" within your budget" if budget else "") + (
        " and your requirements" if attributes else ""
    )
    return (
        f"I found {count} {noun} that {verb} your request{extras}. "
        "They are ranked by rating and availability."
    )


def comparison_text(result: CompareProductsOutput) -> str:
    differing = sum(1 for row in result.rows if row.differs)
    return (
        f"Here is a side-by-side comparison of {len(result.products)} products. "
        f"{differing} of {len(result.rows)} specifications differ."
    )


def reason_for(card: ProductCard) -> str:
    parts: list[str] = []
    if card.rating_average is not None and card.rating_count:
        who = f"{card.rating_count} {plural(card.rating_count, 'reviewer')}"
        parts.append(f"Rated {card.rating_average:.1f} out of 5 by {who}")
    parts.append(
        {"in_stock": "in stock", "low_stock": "low in stock"}.get(card.availability, "unavailable")
    )
    return ", ".join(parts).capitalize() + "."


def reasons_for(cards: Sequence[ProductCard]) -> dict[str, str]:
    return {card.slug: reason_for(card) for card in cards}
