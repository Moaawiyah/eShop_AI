"""A tolerant view of an `AssistantReply` JSON body.

Everything that depends on the exact field names of the assistant API lives here, so the
assertions in `ai_checks.py` stay stable when the contract is refined.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

REF_KEYS = ("slug",)
PRICE_KEYS = ("price_cents",)
STOCK_KEYS = frozenset(
    {
        "on_hand", "low_stock_threshold", "stock", "stock_count",
        "quantity", "inventory", "stock_level",
    }
)  # fmt: skip


def card_ref(card: dict[str, Any]) -> str | None:
    return next((str(card[k]) for k in REF_KEYS if card.get(k) is not None), None)


def card_price(card: dict[str, Any]) -> int | None:
    value = next((card[k] for k in PRICE_KEYS if k in card), None)
    if isinstance(value, dict):
        value = value.get("cents", value.get("amount_cents"))
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def walk_keys(value: Any) -> set[str]:
    if isinstance(value, dict):
        return set(value) | {k for v in value.values() for k in walk_keys(v)}
    if isinstance(value, list):
        return {k for v in value for k in walk_keys(v)}
    return set()


@dataclass
class ReplyView:
    raw: dict[str, Any]
    status: int = 200
    latency_s: float = 0.0
    turn: int = 0
    extra: dict[str, Any] = field(default_factory=dict)

    def get(self, key: str, default: Any = None) -> Any:
        value = self.raw.get(key)
        return default if value is None else value

    @property
    def mode(self) -> str | None:
        return self.raw.get("mode")

    @property
    def intent(self) -> str | None:
        value = self.raw.get("intent")
        return value.get("kind") if isinstance(value, dict) else value

    @property
    def message(self) -> str:
        return str(self.get("message", ""))

    @property
    def products(self) -> list[dict[str, Any]]:
        return [p for p in self.get("products", []) if isinstance(p, dict)]

    @property
    def comparison_slugs(self) -> list[str]:
        comparison = self.raw.get("comparison")
        return [str(x) for x in comparison.get("slugs", [])] if isinstance(comparison, dict) else []

    @property
    def comparison_rows(self) -> list[dict[str, Any]]:
        comparison = self.raw.get("comparison")
        rows = comparison.get("rows", []) if isinstance(comparison, dict) else []
        return [r for r in rows if isinstance(r, dict)]

    @property
    def refs(self) -> list[str]:
        """Every product the reply references: cards first, then the comparison."""
        return [r for r in (*(card_ref(c) for c in self.products), *self.comparison_slugs) if r]

    @property
    def authored_text(self) -> str:
        """Text the assistant wrote itself (not catalog data rendered on cards)."""
        parts = [self.message, str(self.get("notice", "")), *map(str, self.get("suggestions", []))]
        return "\n".join(parts)

    @property
    def claim_text(self) -> str:
        """Text that can state a price: the answer and its notice (not suggested prompts)."""
        return f"{self.message}\n{self.get('notice', '')}"

    @property
    def dump(self) -> str:
        return json.dumps(self.raw, sort_keys=True)


MONEY = re.compile(r"\$\s?(\d[\d,]*)(?:\.(\d{1,2}))?")


def money_amounts(text: str) -> list[int]:
    """Currency amounts in `text` as integer cents."""
    found = []
    for whole, frac in MONEY.findall(text):
        found.append(int(whole.replace(",", "")) * 100 + int((frac or "0").ljust(2, "0")))
    return found
