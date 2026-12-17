"""Ground truth for the assertions: the catalog read straight from PostgreSQL with plain SQL,
independent of the services under test (no AI module, no catalog service)."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from sqlalchemy import Engine, text

PRODUCTS = text(
    """
    SELECT p.id, p.slug, p.sku, p.name, p.price_cents, p.status, p.source, p.category_id,
           COALESCE(i.on_hand, 0) AS on_hand, COALESCE(i.low_stock_threshold, 0) AS threshold
    FROM products p LEFT JOIN inventory_items i ON i.product_id = p.id
    """
)
CATEGORIES = text("SELECT id, slug, parent_id FROM categories")
SPECS = text(
    """
    SELECT s.product_id, a.key, s.value_numeric, s.value_text, s.value_bool
    FROM product_specs s JOIN category_attributes a ON a.id = s.attribute_id
    """
)


@dataclass(frozen=True)
class Row:
    id: int
    slug: str
    sku: str
    name: str
    price_cents: int
    status: str
    source: str
    categories: tuple[str, ...]  # slugs from the category up to its root
    specs: dict[str, Any] = field(default_factory=dict)
    on_hand: int = 0
    threshold: int = 0


class Truth:
    def __init__(self, rows: list[Row]) -> None:
        self.rows = rows
        self.by_ref: dict[str, Row] = {}
        for row in rows:
            for ref in (str(row.id), row.slug, row.sku):
                self.by_ref[ref] = row

    def find(self, ref: object) -> Row | None:
        return self.by_ref.get(str(ref))

    def stock_numbers(self) -> set[int]:
        return {n for row in self.rows for n in (row.on_hand, row.threshold)}


def _value(numeric: Decimal | None, string: str | None, boolean: bool | None) -> Any:
    if numeric is not None:
        return float(numeric)
    return string if string is not None else boolean


def load_truth(engine: Engine) -> Truth:
    with engine.connect() as conn:
        cats = {c.id: (c.slug, c.parent_id) for c in conn.execute(CATEGORIES)}
        specs: dict[int, dict[str, Any]] = {}
        for s in conn.execute(SPECS):
            specs.setdefault(s.product_id, {})[s.key] = _value(
                s.value_numeric, s.value_text, s.value_bool
            )
        rows = []
        for p in conn.execute(PRODUCTS):
            path: list[str] = []
            current: int | None = p.category_id
            while current is not None:
                slug, current = cats[current]
                path.append(slug)
            rows.append(
                Row(p.id, p.slug, p.sku, p.name, p.price_cents, p.status, p.source, tuple(path),
                    specs.get(p.id, {}), p.on_hand, p.threshold)
            )  # fmt: skip
    return Truth(rows)
