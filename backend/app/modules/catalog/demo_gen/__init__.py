"""Deterministic generator of the expanded demo dataset (SHOP-063, FR-IMP-023, AC-027).

`generate_products()` returns product documents in the format of `demo/products.json`; the same
seed always yields the same documents. Hand-written products keep their ids (`demo-0001` to
`demo-0060`); generated ones continue the numbering. GTINs use the restricted-circulation
prefix 29, so none can belong to a real product.
"""

from __future__ import annotations

import random
from datetime import date, timedelta
from typing import Any

from app.modules.catalog.demo_gen.gtin import restricted_gtin13
from app.modules.catalog.demo_gen.names import (
    AUTHORS,
    BADGES,
    ENDINGS,
    MIDDLES,
    ONSETS,
    REVIEWS,
    TIER_SUFFIXES,
)
from app.modules.catalog.demo_gen.profiles import Profile
from app.modules.catalog.demo_gen.profiles_devices import DEVICE_PROFILES
from app.modules.catalog.demo_gen.profiles_parts import PART_PROFILES

SEED = 20261216
FIRST_NUMBER = 61
EPOCH = date(2023, 1, 1)
RELEASE_DAYS = 1400
PROFILES = (*DEVICE_PROFILES, *PART_PROFILES)


def _price(tier: float, low: int, high: int) -> int:
    raw: float = low + (high - low) * tier**1.3
    return max(round(raw / 1000) * 1000 - 1, 999)  # ends in 99 cents, never below $9.99


def _list_price(rng: random.Random, price: int) -> int | None:
    """A crossed-out price for about a third of the products, always above the price."""
    if rng.random() >= 0.3:
        return None
    return price + max(round(price * rng.choice((0.08, 0.12, 0.2)) / 1000) * 1000, 1000)


def _pick(rng: random.Random, options: tuple[Any, ...], tier: float) -> Any:
    index = round(tier * (len(options) - 1)) + rng.choice((-1, 0, 0, 1))
    return options[min(max(index, 0), len(options) - 1)]


def _stock(rng: random.Random, tier: float) -> dict[str, int]:
    threshold = rng.choice((3, 5, 5, 10))
    roll = rng.random()
    if roll < 0.08:
        on_hand = 0
    elif roll < 0.20:
        on_hand = rng.randint(1, threshold)
    else:  # cheap products are the heavily stocked ones
        on_hand = threshold + 1 + round(200 * (1 - tier) ** 1.5) + rng.randint(0, 25)
    return {"on_hand": on_hand, "low_stock_threshold": threshold}


def _reviews(rng: random.Random) -> list[dict[str, Any]]:
    reviews: list[dict[str, Any]] = []
    for _ in range(rng.choice((0, 1, 2, 3, 3, 4))):
        rating = rng.choices((5, 4, 3, 2, 1), (40, 35, 15, 7, 3))[0]
        title, body = rng.choice(REVIEWS[rating])
        reviews.append({"author": f"Demo shopper {rng.choice(AUTHORS)}", "rating": rating,
                        "title": title, "body": body})  # fmt: skip
    return reviews


def _model(rng: random.Random, used: set[str]) -> str:
    while True:
        word = rng.choice(ONSETS) + rng.choice(MIDDLES) + rng.choice(ENDINGS)
        if word not in used:
            used.add(word)
            return word.capitalize()


def _slug(name: str) -> str:
    return "-".join("".join(c for c in w if c.isalnum()) for w in name.lower().split())


def _product(rng: random.Random, profile: Profile, number: int, used: set[str]) -> dict[str, Any]:
    tier = rng.random()
    brand = rng.choice(profile.brands)
    specs = {key: _pick(rng, options, tier) for key, options in profile.specs.items()}
    suffix = next(text for limit, text in TIER_SUFFIXES if tier < limit)
    badge = BADGES[profile.badge](specs[profile.badge]) if profile.badge else ""
    parts = [brand, _model(rng, used), suffix, badge, rng.choice(profile.types)]
    name = " ".join(p for p in parts if p)
    price = _price(tier, *profile.price_cents)
    index = number - FIRST_NUMBER
    status = "draft" if index % 61 == 60 else "archived" if index % 97 == 96 else "active"
    highlights = ", ".join(f"{k.replace('_', ' ')} {specs[k]}" for k in list(specs)[:3])
    return {
        "external_id": f"demo-{number:04d}",
        "sku": f"{profile.code}-{number:04d}",
        "slug": _slug(name),
        "name": name,
        "brand": brand,
        "category": profile.category,
        "mpn": f"{brand[:2].upper()}-{profile.code[-2:]}{number:04d}",
        "gtin": restricted_gtin13(number),
        "description": f"{name} is a synthetic demo product with {highlights}.",
        "price_cents": price,
        "list_price_cents": _list_price(rng, price),
        "status": status,
        "released_on": (EPOCH + timedelta(days=rng.randrange(RELEASE_DAYS))).isoformat(),
        "stock": _stock(rng, tier),
        "specs": specs,
        "reviews": _reviews(rng),
    }  # fmt: skip


def generate_products() -> list[dict[str, Any]]:
    """All generated products, in a fixed order."""
    rng = random.Random(SEED)  # noqa: S311 - synthetic data, not security
    used: set[str] = set()
    number = FIRST_NUMBER
    products: list[dict[str, Any]] = []
    for profile in PROFILES:
        for _ in range(profile.count):
            products.append(_product(rng, profile, number, used))
            number += 1
    return products
