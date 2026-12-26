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
ASK_BUDGET = (
    "I could not read your budget, so I have not recommended anything yet. What is the most you "
    "want to spend, in US dollars?"
)
ASK_KIND = (  # nothing to search for is not "no match"
    "What kind of product are you looking for, for example a laptop, a monitor or headphones? "
    "I have not searched the catalog yet."
)
ASK_CURRENCY = (
    "This store prices everything in US dollars, so I have not applied your budget. What is your "
    "budget in US dollars?"
)
ASK_PRICE_RANGE = (
    "Your minimum price is higher than your maximum price, so nothing can fit both. What price "
    "range do you want?"
)


# No amount in either question: every amount a reply states has to be a card price (AC-041).
ASK_DIRECTION = (
    "Should I look for products up to the amount you mentioned, from that amount, or at any "
    "price? I have not recommended anything yet."
)
# the question is still open: a short form with examples and a way out
ASK_DIRECTION_AGAIN = (
    'Please answer "up to", "from" or "any price". For example, "up to" means that amount is the '
    "most you want to spend. I have not recommended anything yet."
)
ASK_BUDGET_AGAIN = (
    'Please tell me the most you want to spend in US dollars, or say "any price". I have not '
    "recommended anything yet."
)
KEPT_LIMIT_NOTICE = (
    "I kept your earlier price limit and did not read the other price as a new one. To change "
    'it, say for example "actually" with the new limit.'
)
NO_LIMIT_NOTICE = "No price limit is applied."


def ask_conflict(names: Sequence[str]) -> str:
    """`names` are catalog attribute names or "brand"."""
    listed = ", ".join(n.lower() for n in names)
    return (
        f"Your request asks for two things that exclude each other ({listed}), so no product can "
        f"meet both. Which {listed} do you want?"
    )


def unknown_brand_notice(brands: Sequence[str]) -> str:
    """`brands` come from the fixed list of maker names in `brands.py`."""
    listed = ", ".join(brands[:5])
    return f"I do not have the brand {listed} in this catalog, so I could not filter on it."


def _named(brands: Sequence[str]) -> str:
    """ "A", "A and B", "A, B and C"."""
    first, last = ", ".join(brands[:4]), brands[4:5] or ()
    if last:
        return f"{first} and {last[0]}"
    head, _, tail = first.rpartition(", ")
    return f"{head} and {tail}" if head else tail


def ask_brand(brands: Sequence[str]) -> str:
    """`brands` are catalog brand names. "Yes" leaves them out; "no" does not filter."""
    return f"Should I leave out {_named(brands)}? I have not recommended anything yet."


def unanswered_brand_notice(brands: Sequence[str]) -> str:
    listed = _named(brands)
    return (
        f'I have not left out {listed}. Say "leave out {listed}" if you do not want '
        f"{'it' if len(brands) == 1 else 'them'}."
    )


def _dollars(cents: int) -> str:
    dollars, rest = divmod(cents, 100)
    return f"${dollars:,}" + (f".{rest:02d}" if rest else "")


def dropped_minimum_notice(cents: int) -> str:
    return (
        f"Your minimum price of {_dollars(cents)} was for a different kind of product, so I have "
        "not applied it here."
    )


def no_match_text(min_cents: int | None) -> str:
    """A minimum price is named: the shopper may not see it anywhere else."""
    if min_cents is None:
        return NO_MATCH_TEXT
    return (
        "I could not find an active product in this catalog that costs at least "
        f"{_dollars(min_cents)} and meets all of your requirements."
    )


def unsearched_sizes_notice(sizes: Sequence[str]) -> str:
    listed = _named([f"{size} inch" for size in sizes])
    return f"I could not search every size in one request. Not searched: {listed}."


def dropped_brand_notice(brands: Sequence[str]) -> str:
    """`brands` are catalog brand names."""
    listed = ", ".join(brands[:5])
    return (
        f"You asked for {listed} with a different kind of product, so I have not limited these "
        f"results to it. Ask for {listed} if you want only that brand."
    )


SPEC_UNKNOWN = (
    "I do not have a reliable explanation for that term. Try asking about a specification such "
    "as RAM, SSD, refresh rate or resolution."
)
NOT_ENOUGH_TO_COMPARE = (
    "I need at least two products to compare. Name them, or ask me to compare the products I "
    "just showed."
)


def compare_limit(most: int) -> str:
    return f"I can compare up to {most} products at a time."


def names_left_out() -> str:
    return "I did not read every name in your message. Name up to four products to compare."


def unplaced_words(phrase: str) -> str:
    """`phrase` is the shopper's own words, as in `product_not_found`. Claims nothing."""
    return f'I was not sure what you meant by "{phrase}".'


def product_not_found(phrase: str) -> str:
    """`phrase` is the shopper's own words: redacted, plain word characters, length-capped."""
    return (
        f'I could not find an available product called "{phrase}" in this catalog, so it is not '
        "compared."
    )


def ambiguous_product(phrase: str, names: Sequence[str]) -> str:
    """`names` are catalog product names."""
    return (
        f'More than one product matches "{phrase}" ({"; ".join(names[:3])}), so I did not pick '
        "one. Use the full name."
    )


def unsure_product(phrase: str, names: Sequence[str]) -> str:
    """Asks instead of guessing; `phrase` as above, `names` are catalog product names."""
    if not names:
        return f'I am not sure which product "{phrase}" means. Use the full name.'
    return (
        f'I am not sure which product "{phrase}" means, so I did not add it. Did you mean '
        f"{names[0]}?"
    )


def product_unavailable(name: str) -> str:
    return f'"{name}" is no longer available, so it is not compared.'


def out_of_stock(name: str) -> str:
    return f"{name} is currently out of stock."


def nothing_to_compare(found: Sequence[str], *, reported: bool) -> str:
    """Fewer than two products remain; `reported` says a notice explains why."""
    if len(found) == 1:
        return (
            f"I only found {found[0]}, so there is nothing to compare it with: I need at least two "
            "products."
        )
    if reported:
        return "There is nothing to compare: I need two products that I can find in this catalog."
    return NOT_ENOUGH_TO_COMPARE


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
    names = [p.name for p in result.products]
    return (
        f"I compared {', '.join(names[:-1])} and {names[-1]} side by side. "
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
