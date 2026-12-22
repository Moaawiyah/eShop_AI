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


MODEL_MISSING = (
    "I could not find that exact model in this catalog, so I have no facts, price or availability "
    "for it."
)
MODEL_MISSING_NOTICE = (
    "I could not find that exact model in this catalog. The products shown are other models."
)
COMPARE_MISSING_NOTICE = "I could not find one of the products you named in this catalog."
OUTSIDE_PRICE = "{name} is in this catalog, but its simulated price is outside your price limit."
ONE_OF_SEVERAL = (
    "I could not find every product you named in this catalog, so there is nothing to compare. "
)
PART_NOTICE = (
    "I cannot filter by the exact part you named. Check each product's specifications for it."
)
NOT_STATED = "Anything not listed on the product page is not stated by the recorded sources."


def named_text(count: int) -> str:
    """The shopper named a product line that several products belong to, or one without details."""
    noun = plural(count, "product")
    verb = "matches" if count == 1 else "match"
    return f"{count} {noun} in this catalog {verb} that name. Open one to see its specifications."


def product_text(
    name: str, specifications: Sequence[tuple[str, str]], unstated: Sequence[str]
) -> str:
    """Sourced values of one product, copied from the live catalog (never from a model)."""
    parts = [f"{name} is in this catalog. The card shows its simulated price and availability."]
    if unstated:
        parts.append(f"The recorded sources do not state: {', '.join(unstated)}.")
    if specifications:
        listed = "; ".join(f"{label}: {value}" for label, value in specifications)
        parts.append(f"Sourced specifications: {listed}.")
    return " ".join([*parts, NOT_STATED])


def plural(count: int, singular: str, plural_form: str | None = None) -> str:
    """English noun agreement: only a count of exactly one takes the singular."""
    return singular if count == 1 else plural_form or f"{singular}s"


def recommendation_text(
    count: int, *, budget: bool, attributes: bool, partial: bool = False, rated: bool = True
) -> str:
    """`rated`: some shown product has a rating; without any (the `realworld` catalog) the
    ranking used availability and price only, and the text says so."""
    order = "rating and availability" if rated else "availability and price"
    noun = plural(count, "product")
    verb = "fits" if count == 1 else "fit"
    if partial:  # some requirement could not be applied: never claim a full match
        return (
            f"I found {count} {noun} that {verb} the requirements I could apply"
            f"{' and your budget' if budget else ''}. "
            "Check the note below for what I could not apply. "
            f"They are ranked by {order}."
        )
    extras = (" within your budget" if budget else "") + (
        " and your requirements" if attributes else ""
    )
    return f"I found {count} {noun} that {verb} your request{extras}. They are ranked by {order}."


def applied_text(count: int, applied: Sequence[str]) -> str:
    """Genuine products: say what was applied instead of "matches your request", because a wish
    that no rule reads ("lightest", "quiet") was not checked. `applied` holds fixed or catalog
    words, never the shopper's text."""
    noun = plural(count, "product")
    if not applied:
        return (
            f"I found {count} {noun} by searching for your words. I did not check other wishes, so "
            "compare the specifications."
        )
    return (
        f"I found {count} {noun}. I applied: {'; '.join(applied)}. Anything else in your question "
        "was not checked, so compare the specifications."
    )


def dollars(cents: int) -> str:
    whole, rest = divmod(cents, 100)
    return f"${whole:,}.{rest:02d}" if rest else f"${whole:,}"


def verified_comparison_text(result: CompareProductsOutput) -> str:
    """A value that the sources give for one product only is unknown, not a difference."""
    recorded = [[c.display for c in row.cells if c is not None] for row in result.rows]
    complete = sum(len(values) == len(result.products) for values in recorded)
    differing = sum(row.differs for row in result.rows)
    partly = len(result.rows) - complete
    text = (
        f"Here is a side-by-side comparison of {len(result.products)} products. "
        f"{complete} {plural(complete, 'specification is', 'specifications are')} recorded for "
        f"all of them. The recorded values differ in {differing}."
    )
    if partly:
        text += f" {partly} more {plural(partly, 'is', 'are')} not stated for every product."
    return text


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
