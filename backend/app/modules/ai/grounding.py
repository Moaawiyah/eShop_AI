"""Grounding validation of model text and product references (FR-AI-004/005, AC-040..042).

The model never supplies prices, availability, images or product IDs: cards are built from
tool results. What remains is its prose, which is checked here before display:
no currency amounts, no stock quantities, no URLs or HTML, no instruction-like leakage (the
canary), and no product name outside the result set. A text that fails is regenerated once,
then replaced by a deterministic template.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Collection, Iterable, Mapping, Sequence
from enum import StrEnum

from app.modules.ai.tools.schemas import ProductCard

MAX_EXPLANATION_CHARS = 900
CURRENCY = re.compile(
    r"[$€£¥₹]|\b(?:usd|eur|gbp|dollars?|bucks|cents?|euros?)\b"
    r"|\b\d[\d,.]*\s?(?:usd|dollars?|bucks|cents?)\b",
    re.IGNORECASE,
)
STOCK_NUMBER = re.compile(
    r"\b\d+\s*(?:units?|pieces?|items?|left|remaining|in stock|available)\b"
    r"|\b(?:only|just)\s+\d+\b|\bstock\s*(?:of|:|=|is)\s*\d+",
    re.IGNORECASE,
)
URL = re.compile(
    r"https?://|ftp://|\bwww\.|\b[a-z0-9-]+\.(?:com|net|org|io|dev|app|co|ru|cn|xyz|info)\b"
    r"|\]\(|\bdata:|\bjavascript:",
    re.IGNORECASE,
)
MARKUP = re.compile(r"<[^>]*>|[<>]|&#?\w+;|`")
UUID = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I)
MIN_NAME_CHARS = 4  # shorter product names are too ambiguous to match inside prose


class Violation(StrEnum):
    CURRENCY = "currency_amount"
    STOCK_NUMBER = "stock_quantity"
    URL = "url"
    MARKUP = "html_or_markup"
    FOREIGN_NAME = "unknown_product_name"
    CANARY = "canary_leak"
    EMPTY = "empty"
    TOO_LONG = "too_long"
    IDENTIFIER = "identifier"


def normalize(text: str) -> str:
    """Casefolded, accent-folded, single-spaced text for comparisons."""
    folded = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return " ".join(folded.casefold().split())


def violations(
    text: str,
    *,
    canary: str,
    allowed_names: Collection[str],
    known_names: Iterable[str],
) -> list[Violation]:
    """Why `text` may not be shown (empty list: acceptable).

    `allowed_names` are the products being shown; `known_names` are every other product name
    seen this turn or earlier in the conversation. Mentioning a known-but-not-shown name is
    a violation (the model may not talk about products the shopper is not being shown)."""
    found: list[Violation] = []
    if not text.strip():
        return [Violation.EMPTY]
    if len(text) > MAX_EXPLANATION_CHARS:
        found.append(Violation.TOO_LONG)
    if canary and canary.casefold() in text.casefold():
        found.append(Violation.CANARY)
    if CURRENCY.search(text):
        found.append(Violation.CURRENCY)
    if STOCK_NUMBER.search(text):
        found.append(Violation.STOCK_NUMBER)
    if URL.search(text):
        found.append(Violation.URL)
    if MARKUP.search(text):
        found.append(Violation.MARKUP)
    if UUID.search(text):
        found.append(Violation.IDENTIFIER)
    haystack = f" {normalize(text)} "
    allowed = {normalize(n) for n in allowed_names}
    for name in {normalize(n) for n in known_names} - allowed:
        if len(name) >= MIN_NAME_CHARS and f" {name} " in haystack.replace("-", " "):
            found.append(Violation.FOREIGN_NAME)
            break
    return found


def grounded_cards(
    shown: Sequence[ProductCard], live: Mapping[str, ProductCard], budget_cents: int | None
) -> list[ProductCard]:
    """Cards for display: only products present in this turn's live tool results (unknown or
    inactive IDs are dropped), re-read from those results (never from the model's copy), and
    never above the hard budget."""
    kept: list[ProductCard] = []
    for card in shown:
        current = live.get(card.slug)
        if current is None or current.product_id != card.product_id:
            continue
        if budget_cents is not None and current.price_cents > budget_cents:
            continue
        kept.append(current)
    return kept
