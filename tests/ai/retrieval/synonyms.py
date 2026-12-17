"""Option (a): a small curated synonym map for keyword expansion (generic electronics words).

Each key is a shopper word; the values are catalog words it may stand for. Written for the
benchmark as a plausible hand-curated glossary; it overlaps the vocabulary of the evaluation
queries by design (the report discloses this as an optimistic baseline for option (a)).
"""

from __future__ import annotations

SYNONYMS: dict[str, tuple[str, ...]] = {
    "notebook": ("laptop", "ultrabook"),
    "notebooks": ("laptop", "ultrabook"),
    "earphones": ("earbuds",),
    "earphone": ("earbuds",),
    "headphones": ("headphones", "headset", "earbuds"),
    "gamepad": ("controller",),
    "gamepads": ("controller",),
    "wifi": ("mesh", "router", "wi-fi"),
    "television": ("tv", "oled", "led"),
    "tv": ("tv", "oled", "led"),
    "blacks": ("oled",),
    "graphics": ("graphics", "gpu"),
    "gpu": ("graphics",),
    "battery": ("power", "bank", "mah"),
    "memory": ("memory", "ddr5", "ddr4", "ram"),
    "sticks": ("memory",),
    "flash": ("ssd",),
    "storage": ("ssd", "drive"),
    "drive": ("ssd", "drive"),
    "disk": ("drive", "hdd"),
    "smartphone": ("phone",),
    "phone": ("phone",),
    "tablet": ("tablet",),
    "charger": ("charger", "power"),
    "console": ("console",),
    "cable": ("wireless",),
    "wires": ("wireless",),
    "wireless": ("wireless", "bluetooth"),
    "internet": ("router",),
    "cpu": ("processor",),
    "processor": ("processor",),
    "pc": ("desktop", "tower"),
    "computer": ("laptop", "desktop"),
    "gaming": ("gaming",),
    "screen": ("monitor", "tv"),
    "display": ("monitor", "tv"),
}
