"""Shared helpers that turn source rows into verified products (SHOP-128).

A composer never invents: a value enters only when the source states it, unambiguously and
identically for every row of the model, and the quote is the source's own field and text.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation

from app.integrations.product_data.realworld.manifest import Fact, VerifiedProduct

MIN_FACTS = 2


@dataclass(frozen=True, slots=True)
class Candidate:
    product: VerifiedProduct
    newest: date  # orders candidates only; never shown (market dates are often unreliable)
    photograph_title: str | None = None  # a Commons file to review, not an accepted photograph


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.casefold().replace("+", "-plus")).strip("-")


def external_id(brand: str, model: str) -> str:
    return f"rw-{slug(brand)}-{slug(model)}"[:90].rstrip("-")


def plain(value: Decimal) -> Decimal:
    """Without trailing zeros or an exponent (`350`, never `3.5E+2`)."""
    return Decimal(f"{value.normalize():f}")


def number(text: str | None) -> Decimal | None:
    try:
        value = Decimal((text or "").strip())
    except InvalidOperation:
        return None
    return plain(value) if value.is_finite() and value > 0 else None


def fact(value: bool | Decimal | str, url: str, quote: str, note: str | None = None) -> Fact:
    return Fact(value=value, source_url=url, quote=quote[:600], note=note)


SPELLED_OUT = ("NVIDIA", "HP ", "MSI ", "LG ", "HTC ", "LCD")  # letters that sound like a vowel


def article(word: str) -> str:
    """`a` or `an` before a word or a number (8, 85, 11 and 18 start with a vowel sound)."""
    vowel = (
        word[:1].lower() in "aeio"
        or f"{word} ".startswith(SPELLED_OUT)
        or re.match(r"(8\d*|11|18)(\D|$)", word) is not None
    )
    return "an" if vowel else "a"


def balanced(candidates: Iterable[Candidate], *, per_brand: int, total: int) -> list[Candidate]:
    """At most `per_brand` of each brand and `total` overall, taken round-robin so no brand
    crowds out the others; identified (GTIN) and newer products first. Deterministic."""
    by_brand: dict[str, list[Candidate]] = defaultdict(list)
    for item in candidates:
        by_brand[item.product.brand].append(item)
    queues: list[Sequence[Candidate]] = [
        sorted(
            items,
            key=lambda c: (c.product.gtin is None, -c.newest.toordinal(), c.product.external_id),
        )[:per_brand]
        for _, items in sorted(by_brand.items())
    ]
    picked: list[Candidate] = []
    for position in range(per_brand):
        picked += [queue[position] for queue in queues if position < len(queue)]
    return picked[:total]
