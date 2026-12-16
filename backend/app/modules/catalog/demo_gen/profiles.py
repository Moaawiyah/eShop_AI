"""Profile type and shared option lists of the expanded demo dataset (SHOP-063): data, not logic.

Option tuples run from the budget end to the premium end; the generator picks an index that
follows the product's price tier. All brands, chips and platforms are fictional.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

Options = tuple[Any, ...]


@dataclass(frozen=True)
class Profile:
    category: str  # full category path
    code: str  # SKU prefix
    types: tuple[str, ...]  # product type nouns used in names
    brands: tuple[str, ...]
    price_cents: tuple[int, int]  # budget and premium end
    specs: dict[str, Options]  # every attribute of the category schema
    badge: str | None = None  # spec key shown in the name (see `names.BADGES`)
    count: int = 18


LAPTOP_BRANDS = ("Brightlane", "Helion Works", "Lumora", "Orbiton", "Quillon", "Vexel", "Zenvara")
PHONE_BRANDS = ("Brightlane", "Corvane", "Lumora", "Orbiton", "Quillon", "Solvik", "Tarsa")
DISPLAY_BRANDS = ("Brightlane", "Corvane", "Lumora", "Marlowe Labs", "Pyrewave", "Vexel", "Zenvara")
GAME_BRANDS = ("Kestrel Audio", "Nimbus Forge", "Orbiton", "Pyrewave", "Trinova")
PART_BRANDS = ("Arcwave", "Helion Works", "Quillon", "Vexel", "Zenvara")
NET_BRANDS = ("Brightlane", "Corvane", "Helion Works", "Marlowe Labs", "Solvik", "Tarsa", "Zenvara")
AUDIO_BRANDS = ("Kestrel Audio", "Lumora", "Nimbus Forge", "Orbiton", "Solvik")
ACC_BRANDS = (
    "Brightlane",
    "Corvane",
    "Helion Works",
    "Marlowe Labs",
    "Pyrewave",
    "Quillon",
    "Tarsa",
)

CPU = ("Zenvara Z3 6-core 3.2 GHz", "Lumora L5 8-core 3.6 GHz", "Quillon Q7 10-core 3.9 GHz",
       "Vexel V9 12-core 4.2 GHz", "Orbiton Apex 16-core 4.8 GHz")  # fmt: skip
GPU = ("Integrated graphics", "Arcwave AX 760 class", "Arcwave AX 790 class")
COMPUTER: dict[str, Options] = {
    "cpu": CPU,
    "ram_gb": (8, 16, 16, 32, 64),
    "storage_gb": (256, 512, 1000, 2000),
    "os": ("Linux", "Strata OS 11"),
}
LAPTOP: dict[str, Options] = {
    **COMPUTER,
    "screen_size_in": (13.3, 14, 15.6, 16, 17.3),
    "weight_kg": (2.8, 2.1, 1.8, 1.4, 1.2),
    "battery_hours": (5, 8, 12, 16, 20),
}
PHONE: dict[str, Options] = {
    "storage_gb": (64, 128, 256, 512, 1000),
    "ram_gb": (4, 6, 8, 12, 16),
    "os": ("Aurora OS", "Lumen OS"),
    "screen_size_in": (6.1, 6.3, 6.7, 6.9),
}
DISPLAY: dict[str, Options] = {
    "resolution": ("1920x1080", "2560x1440", "3440x1440", "3840x2160"),
    "panel_type": ("VA", "IPS", "OLED"),
}
WATER = ("None", "IPX4", "IPX5", "IPX7")
WIRELESS_AUDIO: dict[str, Options] = {
    "wireless": (False, True),
    "battery_hours": (8, 20, 30, 40, 60),
}
STORAGE: dict[str, Options] = {"capacity_gb": (250, 500, 1000, 2000, 4000)}
CONNECTION: dict[str, Options] = {
    "connection": ("USB-C", "Bluetooth", "2.4 GHz"),
    "wireless": (False, True),
}
ROUTER: dict[str, Options] = {
    "wifi_standard": ("Wi-Fi 6", "Wi-Fi 6E", "Wi-Fi 7"),
    "max_speed_mbps": (1800, 3000, 5400, 9600),
}
