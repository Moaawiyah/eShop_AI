"""Turns a model proposal into a checked search request (ADR-0022: the model proposes, code
verifies). Budgets and attribute hints are read from the shopper's own words; categories,
brands and attribute keys must exist; follow-up phrases use the stored conversation state.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable

from app.modules.ai.intent import MAX_BUDGET_CENTS, AttributeConstraint
from app.modules.ai.state import ShownRef

_NUM = r"\d[\d,]*(?:\.\d{1,2})?"
_UNITS_AFTER = r"(?![\d]|\s?(?:gb|tb|mb|hz|mp|mah|ms|w\b|inch|in\b|\"|%|cores?))"
MONEY = re.compile(
    rf"\$\s?(?P<a>{_NUM})(?P<ka>k)?(?![\w])"  # $1,500  $1.5k
    rf"|(?P<b>{_NUM})\s?(?:dollars?|usd|bucks)\b"  # 1500 dollars
    r"|\b(?:under|below|less than|up to|max(?:imum)?|within|budget(?: of| is)?|at most"
    r"|around|about)"
    rf"\s+(?:\$\s?)?(?P<c>{_NUM}){_UNITS_AFTER}(?P<kc>k)?(?![\w])",
    re.IGNORECASE,
)
RAM = re.compile(r"(\d{1,3})\s?gb(?:\s+of)?\s+(?:ram|memory)\b", re.IGNORECASE)
STORAGE = re.compile(
    r"(\d{1,2}(?:\.\d)?)\s?(tb|gb)(?:\s+of)?\s+(?:ssd|storage|hdd|nvme|disk|drive)\b", re.IGNORECASE
)
REFINEMENT = re.compile(
    r"\b(?:cheaper|less expensive|lower (?:price|budget)|more (?:ram|memory|storage|battery)"
    r"|bigger|larger|smaller|faster|lighter|better|another|something else|other options"
    r"|what about|instead|also|too|with (?:more|\d+\s?gb)|only|but)\b",
    re.IGNORECASE,
)
CHEAPER = re.compile(r"\b(?:cheaper|less expensive|lower (?:price|budget)|more affordable)\b", re.I)
MORE_RAM = re.compile(r"\bmore (?:ram|memory)\b", re.IGNORECASE)
MORE_STORAGE = re.compile(r"\bmore storage\b", re.IGNORECASE)
RAM_STEPS = (4, 8, 16, 32, 64, 128)
STORAGE_STEPS = (128, 256, 512, 1000, 2000, 4000)
TYPICAL_FLOOR = {"ram_gb": 8, "storage_gb": 256}  # "more RAM" without a previous size
ORDINALS = {"first": 0, "second": 1, "third": 2, "fourth": 3, "fifth": 4, "sixth": 5}
NUMBER_WORDS = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "2": 2, "3": 3, "4": 4}
FILLER = frozenset(  # request words that carry no search signal
    {
        *("the", "and", "for", "with", "under", "over", "than", "that", "this", "need", "want"),
        *("show", "find", "some", "good", "best", "cheap", "budget", "please", "looking"),
        *("something", "recommend", "suggest", "compare", "what", "which", "have", "are"),
        *("can", "you"),
    }
)
ALL_REF = re.compile(r"\b(?:all|both|these|those|them|each)\b", re.IGNORECASE)


def money_cents(text: str) -> int | None:
    """The first budget amount the shopper wrote, in integer cents (None when there is none)."""
    first: int | None = None
    for match in MONEY.finditer(text):
        raw = match.group("a") or match.group("b") or match.group("c")
        scale = 1000 if (match.group("ka") or match.group("kc")) else 1
        dollars, _, fraction = raw.replace(",", "").partition(".")
        cents = (int(dollars) * 100 + int((fraction or "0").ljust(2, "0")[:2])) * scale
        if not 0 < cents <= MAX_BUDGET_CENTS:
            continue
        if match.group("c"):  # attached to "under", "up to", "budget": the shopper's limit
            return cents
        first = first if first is not None else cents
    return first


def attribute_hints(text: str) -> list[AttributeConstraint]:
    """Mandatory attribute filters the shopper wrote explicitly (RAM and storage sizes)."""
    hints: list[AttributeConstraint] = []
    if (ram := RAM.search(text)) is not None:
        hints.append(AttributeConstraint(key="ram_gb", minimum=float(ram.group(1))))
    if (disk := STORAGE.search(text)) is not None:
        size = float(disk.group(1)) * (1000 if disk.group(2).lower() == "tb" else 1)
        hints.append(AttributeConstraint(key="storage_gb", minimum=size))
    return hints


def is_refinement(text: str) -> bool:
    return REFINEMENT.search(text) is not None


def wants_cheaper(text: str) -> bool:
    return CHEAPER.search(text) is not None


def raise_minimum(text: str, previous: Iterable[AttributeConstraint]) -> list[AttributeConstraint]:
    """ "More RAM" / "more storage": the next standard size above the previous minimum."""
    known = {a.key: a for a in previous}
    result: list[AttributeConstraint] = []
    for pattern, key, steps in (
        (MORE_RAM, "ram_gb", RAM_STEPS),
        (MORE_STORAGE, "storage_gb", STORAGE_STEPS),
    ):
        if pattern.search(text):
            floor = (known[key].minimum or 0) if key in known else TYPICAL_FLOOR[key]
            nxt = next((s for s in steps if s > floor), steps[-1])
            result.append(AttributeConstraint(key=key, minimum=float(nxt)))
    return result


def merge_attributes(*groups: Iterable[AttributeConstraint]) -> list[AttributeConstraint]:
    """Later groups replace earlier constraints with the same key; at most three remain."""
    merged: dict[str, AttributeConstraint] = {}
    for group in groups:
        for attribute in group:
            merged[attribute.key] = attribute
    return list(merged.values())[:3]


def tokens(text: str) -> set[str]:
    return {
        t[:-1] if t.endswith("s") and len(t) > 3 else t
        for t in re.findall(r"[a-z0-9]+", text.lower())
    }


def infer_category(text: str, categories: Collection[tuple[str, str]]) -> str | None:
    """The most specific category whose slug words all appear in the text ("gaming laptop"
    -> gaming-laptops); `categories` are (slug, name) pairs from the live catalog."""
    words = tokens(text)
    best: tuple[int, str] | None = None
    for slug, name in categories:
        parts = tokens(slug.replace("-", " ")) | tokens(name)
        slug_parts = tokens(slug.replace("-", " "))
        if slug_parts and slug_parts <= words and (best is None or len(slug_parts) > best[0]):
            best = (len(slug_parts), slug)
        elif tokens(name) and tokens(name) <= words and (best is None or len(parts) > best[0]):
            best = (len(tokens(name)), slug)
    return best[1] if best else None


def brands_in_text(proposed: Iterable[str], text: str) -> list[str]:
    """Only brands the shopper actually named are kept (a model cannot add a hard filter)."""
    words = tokens(text)
    return [b for b in proposed if tokens(b.replace("-", " ")) <= words][:3]


def referenced(text: str, shown: list[ShownRef]) -> list[ShownRef]:
    """Products from the previous answer the text points at ("the first two", "both")."""
    lowered = text.lower()
    chosen: list[int] = []
    for word, index in ORDINALS.items():
        if re.search(rf"\b{word}\b", lowered):
            chosen.append(index)
    count = next(
        (n for w, n in NUMBER_WORDS.items() if re.search(rf"\b(?:first|top) {w}\b", lowered)), 0
    )
    if count:
        chosen = list(range(count))
    elif not chosen and ALL_REF.search(lowered):
        chosen = list(range(len(shown)))
    return [shown[i] for i in dict.fromkeys(chosen) if i < len(shown)]
