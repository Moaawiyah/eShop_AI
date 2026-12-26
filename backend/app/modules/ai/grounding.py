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
    r"https?://|ftp://|\bwww\.|\b[a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z]{2,}\b"  # any domain-like text
    r"|\]\(|\bdata:|\bjavascript:",
    re.IGNORECASE,
)
ABBREVIATIONS = re.compile(r"\b(?:e\.g|i\.e|vs|etc|approx)\.(?=\s|$)", re.IGNORECASE)
NUMBER = re.compile(r"\d{2,}|\d+[.,]\d+")  # prices, quantities and specs all look like this
SPELLED = (
    "zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen"
    "|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety"
)
BIG_NUMBER = re.compile(r"\b(?:hundred|thousand|million|billion|grand)\b", re.IGNORECASE)
SPELLED_MONEY = re.compile(
    rf"\b(?:{SPELLED})\b(?:[\s-]+\w+){{0,4}}?[\s-]+(?:dollars?|bucks|usd|cents?|euros?)\b"
    rf"|\b(?:costs?|costing|price[ds]?|pay(?:ing)?|worth)\b(?:\s+\w+){{0,2}}?\s+(?:{SPELLED})\b",
    re.IGNORECASE,
)
MODEL_TOKEN = re.compile(r"\b(?=[A-Za-z0-9-]*\d)(?=[A-Za-z0-9-]*[A-Za-z])[A-Za-z0-9-]{2,}\b")
COMMON_SPEC_TOKENS = frozenset({"2k", "3d", "4g", "4k", "5g", "8k", "2in1"})
CAPITALISED_RUN = re.compile(r"\b[A-Z][A-Za-z0-9]*(?:[ \t]+[A-Z][A-Za-z0-9]*)+\b")
SENTENCE_START = re.compile(r"(?:^|[.!?]\s+)$")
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
    NUMBER = "number"
    MODEL_NUMBER = "model_number_or_brand"


def normalize(text: str) -> str:
    """Casefolded, accent-folded, single-spaced text for comparisons."""
    folded = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return " ".join(folded.casefold().split())


def scrub(text: str, phrases: Iterable[str], *, away_from_dots: bool = False) -> str:
    """`text` with every allowed phrase replaced by a space: whole phrases only (case-insensitive,
    on word boundaries); with `away_from_dots` also not touching a dot, so a phrase cannot hide
    part of a domain (`Vexel.evil.com`)."""
    before, after = (r"(?<![\w.])", r"(?!\w|\.\w)") if away_from_dots else (r"(?<!\w)", r"(?!\w)")
    for phrase in sorted({p for p in phrases if p}, key=len, reverse=True):
        text = re.sub(before + re.escape(phrase) + after, " ", text, flags=re.IGNORECASE)
    return text


def _unsupported_specifics(text: str) -> list[Violation]:
    """Numbers, spelled-out amounts, model-number-like tokens and brand-like phrases that the
    result set does not account for."""
    found: list[Violation] = []
    if NUMBER.search(text) or BIG_NUMBER.search(text) or SPELLED_MONEY.search(text):
        found.append(Violation.NUMBER)
    tokens = (t for t in MODEL_TOKEN.findall(text) if t.casefold() not in COMMON_SPEC_TOKENS)
    if next(tokens, None) is not None:
        found.append(Violation.MODEL_NUMBER)
    else:
        for run in CAPITALISED_RUN.finditer(text):
            words = run.group().split()
            if SENTENCE_START.search(text[: run.start()]):
                words = words[1:]  # the first word is capitalised because it starts a sentence
            if len(words) >= 2:
                found.append(Violation.MODEL_NUMBER)
                break
    return found


def violations(
    text: str,
    *,
    canary: str,
    allowed_names: Collection[str],
    known_names: Iterable[str],
    allowed_values: Collection[str] = (),
) -> list[Violation]:
    """Why `text` may not be shown (empty list: acceptable).

    `allowed_names` are the names and brands of the products being shown; `known_names` are
    every other product name seen this turn or earlier in the conversation; `allowed_values` are
    spec phrases taken from the result set (for example `16 GB`). Outside those phrases the text
    may contain no number of two or more digits, no decimal, no model-number-like token and no
    run of capitalised words (an unknown brand or product), however it is phrased."""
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
    unabbreviated = ABBREVIATIONS.sub(" ", scrub(text, allowed_names, away_from_dots=True))
    if URL.search(unabbreviated):
        found.append(Violation.URL)
    found += _unsupported_specifics(scrub(text, [*allowed_names, *allowed_values]))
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
    shown: Sequence[ProductCard],
    live: Mapping[str, ProductCard],
    budget_cents: int | None,
    min_budget_cents: int | None = None,
) -> list[ProductCard]:
    """Cards for display: only products present in this turn's live tool results (unknown or
    inactive IDs are dropped), re-read from those results (never from the model's copy), and
    never outside the hard budget."""
    kept: list[ProductCard] = []
    for card in shown:
        current = live.get(card.slug)
        if current is None or current.product_id != card.product_id:
            continue
        if budget_cents is not None and current.price_cents > budget_cents:
            continue
        if min_budget_cents is not None and current.price_cents < min_budget_cents:
            continue
        kept.append(current)
    return kept
