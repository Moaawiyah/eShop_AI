"""Word lists and name builders for synthetic, fictional data."""

from __future__ import annotations

import random

SYLLABLES = (
    "zor", "vex", "lum", "qua", "nex", "tri", "bal", "kor", "myr", "sel", "dra", "fon", "gal",
    "hy", "jun", "kel", "ova", "pir", "rax", "syl", "tev", "ul", "wyn", "xen", "yar", "zil",
)  # fmt: skip
SERIES = ("Nova", "Apex", "Pulse", "Echo", "Vista", "Orbit", "Flux", "Prime", "Lite", "Edge")
FIRST_NAMES = (
    "Alex", "Blair", "Casey", "Dana", "Eden", "Finley", "Gray", "Harper", "Indigo", "Jules",
    "Kai", "Lane", "Morgan", "Nico", "Oakley", "Parker", "Quinn", "Rowan", "Sage", "Tatum",
)  # fmt: skip
LAST_NAMES = (
    "Ashford", "Bellamy", "Calder", "Dunmore", "Ellery", "Fairfax", "Garrick", "Hollis",
    "Ingram", "Jasper", "Kestrel", "Linden", "Marlow", "Norwood", "Ormond", "Pryce",
)  # fmt: skip
SENTENCES = (
    "Built from synthetic specifications for load testing.",
    "Designed to exercise catalog listings and filters.",
    "Fictional product with generated attributes.",
    "Part of the deterministic performance dataset.",
    "Not a real product; no real brand is implied.",
)
REVIEW_TITLES = {
    "low": ("Disappointing", "Not as expected", "Would not buy again"),
    "mid": ("Decent", "Average", "Does the job"),
    "high": ("Great value", "Very happy", "Works perfectly"),
}
REVIEW_BODIES = {
    "low": ("Synthetic review: it fell short.", "Synthetic review: several issues."),
    "mid": ("Synthetic review: acceptable overall.", "Synthetic review: mixed feelings."),
    "high": ("Synthetic review: excellent.", "Synthetic review: highly recommended."),
}


def make_brands(rng: random.Random, count: int) -> list[str]:
    """`count` unique fictional brand names built from syllables."""
    names: dict[str, None] = {}
    while len(names) < count:
        parts = rng.choices(SYLLABLES, k=rng.choice((2, 3)))
        names["".join(parts).title()] = None
    return list(names)


def person_name(rng: random.Random) -> str:
    return f"{rng.choice(FIRST_NAMES)} {rng.choice(LAST_NAMES)}"


def review_tier(rating: int) -> str:
    return "low" if rating <= 2 else "mid" if rating == 3 else "high"
