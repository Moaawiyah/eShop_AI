"""Words shoppers use for a product type, added to the search text of verified products.

A genuine product name often lacks its type ("Sony WH-1000XM6", "Apple iPad Air"), so a search
for "headphones" or "tablet" would miss it (SHOP-128). The demo catalog writes the type into
every name, so the `synthetic` profile does not use this module and its results are unchanged.

These are words for finding a product, never shown to a shopper and never a specification:
type words come from the category, and picture names ("4K") only from the sourced resolution.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable, Mapping
from decimal import Decimal

from app.modules.catalog.categories import AttributeRow
from app.modules.catalog.domain import SpecValue

# Category slug -> words. Departments (the top level) are left out on purpose: "Smartphones &
# Tablets" would make every phone a tablet.
TYPE_WORDS: dict[str, str] = {
    "laptops": "laptop notebook computer",
    "gaming-laptops": "gaming laptop",
    "ultrabooks": "ultrabook",
    "desktop-computers": "desktop computer pc",
    "smartphones": "smartphone phone mobile",
    "budget-phones": "budget phone",
    "flagship-phones": "flagship phone",
    "tablets": "tablet",
    "monitors": "monitor display",
    "gaming-monitors": "gaming monitor",
    "office-monitors": "office monitor",
    "tvs": "tv television",
    "led-tvs": "led tv",
    "oled-tvs": "oled tv",
    "consoles": "game console",
    "gaming-accessories": "gaming accessory",
    "controllers": "controller gamepad",
    "gaming-headsets": "gaming headset headphones",
    "graphics-cards": "graphics card gpu video card",
    "memory": "memory ram",
    "processors": "processor cpu",
    "storage": "storage",
    "external-drives": "external portable drive",
    "ssds": "ssd solid state drive",
    "networking": "wifi network",
    "routers": "router",
    "mesh-systems": "mesh router",
    "headphones": "headphones",
    "earbuds": "earbuds earphones",
    "over-ear-headphones": "over ear headphones",
    "speakers": "speaker",
    "charging": "charging",
    "chargers": "charger",
    "power-banks": "power bank",
    "peripherals": "peripheral",
    "keyboards": "keyboard",
    "mice": "mouse",
}
# Sourced resolution (without spaces) -> its common names.
RESOLUTION_WORDS: dict[str, tuple[str, ...]] = {
    "3840x2160": ("4k", "uhd"),
    "2560x1440": ("1440p", "qhd"),
    "1920x1080": ("1080p", "full hd"),
    "7680x4320": ("8k",),
    "5120x2880": ("5k",),
}
WIFI = re.compile(r"\bwi-?fi ?(\d)(e?)\b", re.IGNORECASE)  # makers write "WiFi 7" or "Wi-Fi 7"
CONSOLE_LINES = ("playstation", "xbox", "nintendo")  # the console before its accessories
PRODUCT_LINES: dict[str, str] = {"playstation 5": "ps5", "playstation 4": "ps4"}


def resolution_words(value: str) -> tuple[str, ...]:
    return RESOLUTION_WORDS.get("".join(value.lower().split()), ())


def type_words(
    name: str,
    category_path: Iterable[str],
    schema: Iterable[AttributeRow],
    specs: Mapping[str, SpecValue],
) -> tuple[str, ...]:
    """Search words for a verified product. A sourced "yes" adds the attribute's own name, so
    "noise cancelling" finds the products that have it."""
    path = tuple(category_path)
    words = [TYPE_WORDS[slug] for slug in path if slug in TYPE_WORDS]
    words += [a.name for a in schema if specs.get(a.key) is True]
    resolution = specs.get("resolution")
    if isinstance(resolution, str):
        words += resolution_words(resolution)
    standard = WIFI.search(f"{name} {specs.get('wifi_standard', '')}")
    if standard:
        version = f"{standard[1]}{standard[2].lower()}"
        words.append(f"wifi wi-fi {version} wifi{version}")
    rate = specs.get("refresh_rate_hz")
    if isinstance(rate, Decimal):
        words.append(f"{math.floor(rate)}hz")
    size = specs.get("screen_size_in")
    if isinstance(size, Decimal):  # sold as "55 inch", measured as 54.6 (`shopper_words`)
        words += {f"{math.floor(size)}in", f"{math.floor(size + Decimal('0.5'))}in"}
    for line, short in PRODUCT_LINES.items():
        if line in name.lower():  # twice for the console itself: it ranks above its accessories
            words += [short, short] if "consoles" in path else [short]
    if "consoles" in path:
        words += [line for line in CONSOLE_LINES if line in name.lower()] * 6
    return tuple(words)
