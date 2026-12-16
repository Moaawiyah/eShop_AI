"""Name, label and review text pools of the expanded demo dataset (SHOP-063): data and tiny helpers.

Model names are invented syllable words, checked for uniqueness by the generator; they are not
real brands or trademarks.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

ONSETS = ("br", "cal", "dar", "el", "fen", "gor", "hal", "ix", "jun", "kav", "lor", "mer", "nov",
          "ost", "pel", "quor", "ran", "sol", "tev", "ulm", "var", "wen", "yar", "zel")  # fmt: skip
MIDDLES = ("a", "e", "i", "o", "u", "ar", "en", "il", "or", "um")
ENDINGS = ("ix", "on", "ar", "us", "ia", "ex", "ora", "eth", "ano", "ion", "yx", "ell")
TIER_SUFFIXES = ((0.25, "Lite"), (0.6, ""), (0.85, "Plus"), (1.01, "Max"))
AUTHORS = ("Ash", "Bao", "Cleo", "Dev", "Esme", "Finn", "Gia", "Hugo", "Ines", "Jago", "Kira",
           "Leo", "Mina", "Noor", "Omar", "Pia", "Quinn", "Rosa", "Sam", "Tara", "Uma",
           "Vik")  # fmt: skip


def storage_label(value: Any) -> str:
    return f"{value / 1000:g} TB" if value >= 1000 else f"{value:g} GB"


BADGES: dict[str, Callable[[Any], str]] = {
    "screen_size_in": lambda v: f"{v:g}-inch",
    "storage_gb": storage_label,
    "capacity_gb": storage_label,
    "memory_gb": storage_label,
    "power_w": lambda v: f"{v:g}W",
    "capacity_mah": lambda v: f"{v:g}mAh",
}
REVIEWS: dict[int, tuple[tuple[str, str], ...]] = {
    5: (("Excellent", "Works exactly as described and feels well built. Easy to recommend."),
        ("Better than expected", "Setup took minutes and everything has run smoothly since.")),
    4: (("Very good", "Solid quality for the price. One small annoyance, nothing serious."),
        ("Good value", "Does what I need and arrived fast. More polish would be perfect.")),
    3: (("Decent", "Fine for everyday use, though a few details feel average."),
        ("Okay overall", "Good in places, ordinary in others. Fair for the price.")),
    2: (("Disappointing", "Not as good as the description suggested and I expected more."),),
    1: (("Not for me", "It did not meet my needs and I would pick another model."),),
}  # fmt: skip
