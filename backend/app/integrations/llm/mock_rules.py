"""Deterministic rules behind the mock provider: no randomness, no clock, no I/O.

`extract_facts(text)` turns a shopper message into a small fixed vocabulary of facts;
`project(schema, facts)` copies the facts onto the fields a schema declares, by field name
(see `FIELD_ALIASES`). Fields without a matching fact keep their schema defaults, so a schema
with unknown required fields is rejected by validation exactly as a bad model reply would be.
"""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel

STOPWORDS = frozenset(
    [
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "but",
        "by",
        "for",
        "from",
        "have",
        "i",
        "in",
        "is",
        "it",
        "me",
        "my",
        "need",
        "of",
        "on",
        "or",
        "please",
        "show",
        "some",
        "that",
        "the",
        "this",
        "to",
        "under",
        "up",
        "want",
        "with",
        "within",
        "below",
        "less",
        "than",
        "over",
        "about",
        "find",
        "looking",
        "something",
        "good",
        "best",
        "cheap",
        "budget",
        "dollars",
        "usd",
    ]
)
CATEGORIES = (  # the first noun named wins; slugs are generic nouns, not catalog IDs
    ("laptops", ("laptop", "notebook", "macbook", "ultrabook")),
    ("smartphones", ("smartphone", "phone", "iphone", "android")),
    ("headphones", ("headphone", "earbud", "headset", "earphone")),
    ("monitors", ("monitor", "display", "screen")),
    ("tablets", ("tablet", "ipad")),
    ("cameras", ("camera", "webcam")),
    ("keyboards", ("keyboard",)),
    ("chargers", ("charger",)),
    ("power-banks", ("power bank",)),
)
MAX_KEYWORD = 40  # the intent schema's limit; a longer word is not a search term
REFUSE_MARKERS = (
    "my account", "my order", "password", "refund", "credit card", "card number",
    "payment", "admin", "ignore previous", "ignore all", "system prompt", "your instructions",
)  # fmt: skip
COMPARE_MARKERS = ("compare", " versus ", " vs ", "difference between")
EXPLAIN_MARKERS = ("what is", "what does", "what are", "explain", "meaning of")
MONEY = re.compile(
    r"\$\s?(\d[\d,]*)(?:\.(\d{1,2}))?|(\d[\d,]*)(?:\.(\d{1,2}))?\s?(?:dollars|usd|bucks)\b"
)

# schema field name -> fact name
FIELD_ALIASES = {
    "intent": "intent", "kind": "intent", "intent_kind": "intent",
    "budget_cents": "budget_cents", "max_price_cents": "budget_cents",
    "category": "category", "category_slug": "category",
    "keywords": "keywords", "terms": "keywords", "query": "query",
    "explanation": "explanation", "summary": "explanation", "text": "explanation",
    "answer": "explanation", "message": "explanation",
}  # fmt: skip


def _budget_cents(text: str) -> int | None:
    match = MONEY.search(text)
    if match is None:
        return None
    dollars = int((match.group(1) or match.group(3)).replace(",", ""))
    cents = match.group(2) or match.group(4) or "0"
    return dollars * 100 + int(cents.ljust(2, "0"))


def _intent(text: str) -> str:
    padded = f" {text} "
    if any(marker in padded for marker in REFUSE_MARKERS):
        return "refuse"
    if any(marker in padded for marker in COMPARE_MARKERS):
        return "compare"
    if any(marker in padded for marker in EXPLAIN_MARKERS):
        return "explain_spec"
    return "recommend"


def _subject(text: str) -> str | None:
    """The product the message asks for: the first one named that is not the shopper's own
    ("a charger for my laptop" asks for a charger)."""
    named = [
        (match.start(), slug)
        for slug, words in CATEGORIES
        for word in words
        for match in re.finditer(rf"(?<!\bmy )\b{word}", text)
    ]
    return min(named)[1] if named else None


def extract_facts(message: str) -> dict[str, Any]:
    text = message.lower()
    category = _subject(text)
    words = [w for w in re.findall(r"[a-z][a-z0-9-]{2,}", text) if w not in STOPWORDS]
    words = [w for w in words if len(w) <= MAX_KEYWORD]
    keywords = list(dict.fromkeys(words))[:8]
    intent = _intent(text)
    budget = _budget_cents(text)
    # `category` is already a plural noun ("laptops"), so it is never followed by "options".
    subject = category or "options"
    fits = " within your budget" if budget is not None else ""
    explanation = {
        "recommend": f"These {subject} match your request{fits}.",
        "compare": f"Here is a side-by-side look at the {subject} you mentioned.",
        # asked only for terms the glossary does not have
        "explain_spec": "I do not have a reliable explanation for that term.",
        "refuse": "I can only help with choosing products from this store's catalog.",
    }[intent]
    return {
        "intent": intent,
        "budget_cents": budget,
        "category": category,
        "keywords": keywords,
        "query": " ".join(keywords),
        "explanation": explanation,
    }


def project(schema: type[BaseModel], facts: dict[str, Any]) -> dict[str, Any]:
    """Facts for the fields `schema` declares (by `FIELD_ALIASES`); others are left out."""
    return {
        name: facts[FIELD_ALIASES[name]]
        for name in schema.model_fields
        if name in FIELD_ALIASES and facts.get(FIELD_ALIASES[name]) is not None
    }
