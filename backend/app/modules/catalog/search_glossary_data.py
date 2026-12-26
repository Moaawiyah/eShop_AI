"""The versioned search glossary (SHOP-077, ADR-0023 option (a)).

Plain code-reviewed data, derived from the demo catalog vocabulary (category slugs, the type
words in product names, specification values) and the tuning split of the retrieval benchmark
(`tests/ai/retrieval/queries_v2.json`). No customer data, no brand names. Bump
`GLOSSARY_VERSION` with every change; `tests/unit/test_search_glossary.py` checks that every
alias points to a real demo category and that every synonym is a safe search word.

CATEGORY_ALIASES: shopper phrase -> category slug. The phrase is replaced by the slug's own
words, so "gaming notebook" is read as "gaming laptops" by the slug-word category inference.
A slug that does not exist in the live catalog is harmless (the words just add nothing).

TERM_SYNONYMS: shopper word -> extra words that occur in product names and key specification
text. One direction only (shopper vocabulary -> catalog vocabulary); a synonym only widens the
text match inside the filtered set, it never replaces the shopper's own word.
"""

from __future__ import annotations

GLOSSARY_VERSION = "search-glossary-2"

CATEGORY_ALIASES: dict[str, str] = {
    # laptops and computers
    "notebook computer": "laptops",
    "laptop computer": "laptops",
    "notebook": "laptops",
    "ultraportable": "ultrabooks",
    "gaming pc": "desktop-computers",
    "desktop pc": "desktop-computers",
    "mini pc": "desktop-computers",
    "desktop": "desktop-computers",
    "tower": "desktop-computers",
    "pc": "desktop-computers",
    # phones and tablets
    "mobile phone": "smartphones",
    "cell phone": "smartphones",
    "smart phone": "smartphones",
    "cellphone": "smartphones",
    "handset": "smartphones",
    "mobile": "smartphones",
    "phone": "smartphones",
    "tablet computer": "tablets",
    # screens
    "television": "tvs",
    "smart tv": "tvs",
    "oled tv": "oled-tvs",
    "led tv": "led-tvs",
    "tv": "tvs",
    "display": "monitors",
    "screen": "tvs-monitors",
    # gaming
    "game console": "consoles",
    "games console": "consoles",
    "handheld": "consoles",
    "game controller": "controllers",
    "gamepad": "controllers",
    "joypad": "controllers",
    "joystick": "controllers",
    "headset": "gaming-headsets",
    # components
    "video card": "graphics-cards",
    "graphics card": "graphics-cards",
    "gpu": "graphics-cards",
    "cpu": "processors",
    "ram": "memory",
    "dimm": "memory",
    # storage and networking
    "solid state drive": "ssds",
    "solid state": "ssds",
    "flash storage": "ssds",
    "nvme": "ssds",
    "hard drive": "external-drives",
    "hard disk": "external-drives",
    "backup": "external-drives",
    "hdd": "external-drives",
    "wireless router": "routers",
    "wifi router": "routers",
    "modem": "routers",
    "whole home": "mesh-systems",
    "range extender": "mesh-systems",
    "wifi extender": "mesh-systems",
    "wifi booster": "mesh-systems",
    "wifi": "networking",
    "internet": "networking",
    # peripherals
    "mouse": "mice",
    # screens, informal
    "telly": "tvs",
    # audio
    "earphone": "earbuds",
    "earpiece": "earbuds",
    "in ear": "earbuds",
    "buds": "earbuds",
    "sound bar": "speakers",
    "soundbar": "speakers",
    # accessories
    "power bank": "power-banks",
    "powerbank": "power-banks",
    "portable battery": "power-banks",
    "battery pack": "power-banks",
    "portable charger": "power-banks",
    "wall charger": "chargers",
    "wall plug": "chargers",
    "adapter": "chargers",
}

TERM_SYNONYMS: dict[str, tuple[str, ...]] = {
    "notebook": ("laptop", "ultrabook"),
    "ultraportable": ("ultrabook",),
    "lightweight": ("ultrabook", "portable"),
    "thin": ("ultrabook",),
    "cellphone": ("phone",),
    "mobile": ("phone",),
    "handset": ("phone",),
    "smartphone": ("phone",),
    "earphone": ("earbuds",),
    "earpiece": ("earbuds",),
    "buds": ("earbuds",),
    "headset": ("headphones",),
    "anc": ("noise", "cancelling"),
    "cancelling": ("anc",),
    "canceling": ("anc", "cancelling"),
    "gamepad": ("controller",),
    "joypad": ("controller",),
    "controller": ("gamepad",),
    "television": ("tv", "oled", "led"),
    "display": ("monitor",),
    "screen": ("monitor", "tv"),
    "gpu": ("graphics", "card"),
    "graphics": ("gpu",),
    "cpu": ("processor",),
    "processor": ("cpu",),
    "ram": ("memory", "kit"),
    "memory": ("ram", "kit"),
    "powerbank": ("power", "bank"),
    "adapter": ("charger",),
    "speaker": ("soundbar",),
    "soundbar": ("speaker",),
    "hdd": ("drive",),
    "disk": ("drive", "ssd"),
    "nvme": ("ssd",),
    "pc": ("desktop", "tower"),
    "extender": ("mesh", "router"),
    "booster": ("mesh", "router"),
    "wifi": ("router", "mesh"),
    "wireless": ("bluetooth",),
    "bluetooth": ("wireless",),
}
