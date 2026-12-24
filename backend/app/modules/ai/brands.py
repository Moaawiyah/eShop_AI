"""Brands the shopper named: wanted, excluded, or not sold here.

The known brands come from the live catalog. A short list of well-known real makers (the demo
catalog is fictional) lets the reply name the brand it does not have; any other unknown word is
reported by `leftovers`.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

OTHER_BRANDS = (  # noqa: SIM905 - a readable word list
    "Acer Alienware Amazon AMD Anker Apple Asus Beats Belkin Bose Canon Corsair Dell Fitbit "
    "Garmin Gigabyte Google HP Huawei Intel JBL Kingston Lenovo LG Logitech Microsoft Motorola "
    "MSI Netgear Nikon Nintendo Nokia Nvidia OnePlus Oppo Panasonic Philips Razer Roku Samsung "
    "SanDisk Seagate Sennheiser Sharp Skullcandy Sonos Sony TCL Toshiba Vizio Xiaomi"
).split()
PRODUCT_LINES = {"iphone": "Apple", "ipad": "Apple", "macbook": "Apple", "galaxy": "Samsung",
                 "playstation": "Sony", "xbox": "Microsoft", "thinkpad": "Lenovo"}  # fmt: skip
_CUE = (
    r"(?:not|no|non|never|nothing|none|without|except|excluding|exclude|avoid|skip|hate|dislike"
    r"|other than|anything but|apart from|don't|do not|aren't|isn't)"
)
# words that may stand between a negation and the brand it rules out
_BETWEEN = (
    r"(?:like|want|wanted|buy|get|show|me|a|an|the|any|anything|one|ones|made|from|by|of|brand"
    r"|brands|products?|stuff|interested|in|fan|trust|or|nor|and|either)"
)
NEGATED_AFTER = re.compile(r" (?:is|are)? ?(?:not|no good|out|excluded)\b|[ -]free\b")
ANY_BRAND = re.compile(r"\b(?:any brand|no brand preference|brand (?:does not|doesn't) matter)\b")
FILLER_AROUND = re.compile(
    r"(?:\b(?:made by|from|by|brand(?:ed)?|not|no|except|excluding|without|nothing|anything but"
    r"|other than|avoid|a|an|or|nor|and)\s+){0,3}$"
)


@dataclass(frozen=True, slots=True)
class Brands:
    include: tuple[str, ...] = ()  # catalog slugs
    exclude: tuple[str, ...] = ()
    unknown: tuple[str, ...] = ()  # display names of brands this catalog does not have
    any_brand: bool = False
    spans: tuple[tuple[int, int], ...] = ()


def _names(known: Sequence[tuple[str, str]]) -> list[tuple[str, str, bool]]:
    """(phrase, slug or display name, sold here). A distinctive first word stands for its
    brand ("Kestrel" for Kestrel Audio)."""
    names = [(name.lower(), slug, True) for slug, name in known]
    firsts = [(name.lower().split()[0], slug) for slug, name in known if " " in name]
    names += [(first, slug, True) for first, slug in firsts if len(first) >= 5]
    sold = {name.lower() for _, name in known}
    names += [(b.lower(), b, False) for b in OTHER_BRANDS if b.lower() not in sold]
    names += [(line, maker, False) for line, maker in PRODUCT_LINES.items()]
    return sorted(names, key=lambda n: len(n[0]), reverse=True)


def _negated(before: str, after: str, names: str) -> bool:
    """A negation right before the brand, with at most filler or other brand names between
    ("nothing from X", "no X or Y"); "not too heavy, from X" rules nothing out."""
    if NEGATED_AFTER.match(after):
        return True
    between = rf"(?:[ ,]+(?:{_BETWEEN}|{names}))*"
    return re.search(rf"\b{_CUE}{between}[ ,]+$", before[-80:]) is not None


def read_brands(text: str, known: Sequence[tuple[str, str]]) -> Brands:
    """`text` is prepared, with budget phrases already masked."""
    include: list[str] = []
    exclude: list[str] = []
    unknown: list[str] = []
    spans: list[tuple[int, int]] = []
    names = _names(known)
    any_name = "|".join(re.escape(n[0]) for n in names)
    for phrase, value, sold in names:
        pattern = rf"(?<![a-z0-9]){re.escape(phrase)}(?:'s)?(?![a-z0-9])"
        for match in re.finditer(pattern, text):
            start, end = match.span()
            if any(s < end and start < e for s, e in spans):
                continue
            negated = _negated(text[:start], text[end:], any_name)
            if negated:
                exclude += [value] if sold else []
            else:
                (include if sold else unknown).append(value)
            lead = FILLER_AROUND.search(text[max(0, start - 30) : start])
            spans.append((start - len(lead.group()) if lead else start, end))
    any_brand = ANY_BRAND.search(text)
    if any_brand:
        spans.append(any_brand.span())
    return Brands(
        tuple(dict.fromkeys(include)),
        tuple(dict.fromkeys(exclude)),
        tuple(dict.fromkeys(unknown)),
        any_brand is not None,
        tuple(spans),
    )
