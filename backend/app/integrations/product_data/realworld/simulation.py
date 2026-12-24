"""Simulated commerce data of real products (ADR-0029 rule 9, FR-IMP-029).

Prices and stock are invented here on purpose and labelled as simulated everywhere they are
shown. They are deterministic: the same product always gets the same price and stock, so a
repeated import changes nothing. No market price is read or approximated from a source; the band
only keeps a cable from costing more than a television.
"""

from __future__ import annotations

import hashlib
from bisect import bisect_right
from collections.abc import Mapping
from decimal import Decimal

BANDS_USD: dict[str, tuple[int, int]] = {
    "gaming-laptops": (900, 3200),
    "ultrabooks": (700, 2400),
    "laptops": (450, 2200),
    "desktop-computers": (400, 2600),
    "flagship-phones": (500, 1300),
    "budget-phones": (120, 450),
    "smartphones": (180, 1100),
    "tablets": (160, 1200),
    "oled-tvs": (900, 3500),
    "led-tvs": (250, 1600),
    "tvs": (250, 2500),
    "gaming-monitors": (180, 1200),
    "office-monitors": (110, 800),
    "monitors": (110, 900),
    "consoles": (180, 650),
    "controllers": (25, 180),
    "gaming-headsets": (40, 300),
    "gaming-accessories": (25, 250),
    "graphics-cards": (180, 2000),
    "processors": (90, 700),
    "memory": (40, 300),
    "ssds": (50, 350),
    "external-drives": (55, 300),
    "storage": (50, 350),
    "routers": (50, 500),
    "mesh-systems": (120, 900),
    "networking": (40, 500),
    "over-ear-headphones": (50, 450),
    "earbuds": (30, 300),
    "headphones": (30, 450),
    "speakers": (30, 500),
    "chargers": (15, 120),
    "power-banks": (20, 150),
    "charging": (15, 150),
    "keyboards": (25, 220),
    "mice": (15, 170),
    "peripherals": (15, 220),
}
DEFAULT_BAND = (50, 500)
TIERS = 5
DEFAULT_TIER = 3
# The verified fact that places a product in its band, and where the next tier starts.
TIER_FACTS: dict[str, tuple[tuple[str, tuple[int, ...]], ...]] = {
    "smartphones": (("release_year", (2019, 2021, 2023, 2025)),),
    "processors": (("cores", (6, 8, 12, 24)),),
    "graphics-cards": (("memory_gb", (6, 10, 16, 20)), ("shading_units", (1300, 2600, 4400, 8000))),
    "monitors": (("screen_size_in", (22, 25, 30, 34)),),
    "oled-tvs": (("screen_size_in", (48, 55, 65, 77)),),
    "led-tvs": (("screen_size_in", (40, 50, 65, 75)),),
    "laptops": (("screen_size_in", (12, 14, 16, 17)),),
}
LOW_STOCK_THRESHOLD = 5


def _unit(external_id: str, purpose: str) -> float:
    """A stable number in [0, 1) for one product and purpose."""
    digest = hashlib.sha256(f"{purpose}\x00{external_id}".encode()).digest()
    return int.from_bytes(digest[:6]) / 2**48


def simulated_tier(category: str, facts: Mapping[str, bool | Decimal | str]) -> int:
    """1 to 5 from a verified fact: a newer phone or a larger screen costs more. Still simulated."""
    for key, starts in TIER_FACTS.get(category, ()):
        value = facts.get(key)
        if value is None or isinstance(value, bool):
            continue
        return 1 + bisect_right(starts, Decimal(value))
    return DEFAULT_TIER


def simulated_price_cents(external_id: str, category: str, tier: int) -> int:
    """Integer cents ending in .99, inside the band's `tier` (1 lowest, 5 highest)."""
    low, high = BANDS_USD.get(category, DEFAULT_BAND)
    position = (min(max(tier, 1), TIERS) - 1 + _unit(external_id, "price")) / TIERS
    dollars: float = low * (high / low) ** position
    return max(1, round(dollars)) * 100 - 1


def simulated_stock(external_id: str) -> int:
    """Units on hand: mostly in stock, some low, a few sold out."""
    draw = _unit(external_id, "stock")
    if draw < 0.04:
        return 0
    if draw < 0.14:
        return 1 + int(_unit(external_id, "low") * LOW_STOCK_THRESHOLD)
    return LOW_STOCK_THRESHOLD + 5 + int(_unit(external_id, "units") * 90)
