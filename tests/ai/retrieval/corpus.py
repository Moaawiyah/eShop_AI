"""The retrieval corpus: active demo products read from PostgreSQL (SHOP-072 benchmark).

Only trusted catalog fields feed the embedding text (name, brand, category, description and
specifications). Reviews are user-generated and never embedded.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any

import psycopg

SQL = """
SELECT p.id, p.slug, p.name, b.name, c.slug, p.description, p.price_cents, p.search_text,
       p.rating_average, p.rating_count,
       CASE WHEN COALESCE(i.on_hand, 0) = 0 THEN 'out_of_stock'
            WHEN i.on_hand <= i.low_stock_threshold THEN 'low_stock' ELSE 'in_stock' END
FROM products p JOIN brands b ON b.id = p.brand_id JOIN categories c ON c.id = p.category_id
LEFT JOIN inventory_items i ON i.product_id = p.id
WHERE p.status = 'active' ORDER BY p.id
"""
SPEC_SQL = """
SELECT s.product_id, a.key, a.name, a.unit, s.value_numeric, s.value_text, s.value_bool
FROM product_specs s JOIN category_attributes a ON a.id = s.attribute_id
"""


@dataclass(slots=True)
class Doc:
    id: int
    slug: str
    name: str
    brand: str
    category: str
    description: str
    price_cents: int
    availability: str
    rating: float
    rating_count: int
    specs: dict[str, Any] = field(default_factory=dict)
    spec_labels: list[tuple[str, Any, str | None]] = field(default_factory=list)

    def embedding_text(self) -> str:
        parts = [f"{self.name}. Brand: {self.brand}. Category: {self.category.replace('-', ' ')}."]
        parts.append(self.description)
        for label, value, unit in self.spec_labels:
            shown = "yes" if value is True else "no" if value is False else value
            parts.append(f"{label}: {shown}{' ' + unit if unit else ''}.")
        return " ".join(parts)


def connect() -> psycopg.Connection[Any]:
    return psycopg.connect(
        host=os.environ["POSTGRES_HOST"],
        port=int(os.environ["POSTGRES_PORT"]),
        dbname=os.environ["POSTGRES_DB"],
        user=os.environ["POSTGRES_MIGRATION_USER"],
        password=os.environ["POSTGRES_MIGRATION_PASSWORD"],
        autocommit=True,
    )


def load_docs(conn: psycopg.Connection[Any]) -> list[Doc]:
    docs = {
        r[0]: Doc(r[0], r[1], r[2], r[3], r[4], r[5], r[6], r[10], float(r[8] or 0), r[9])
        for r in conn.execute(SQL).fetchall()
    }
    for pid, key, label, unit, num, text, flag in conn.execute(SPEC_SQL).fetchall():
        if pid in docs:
            value = flag if flag is not None else text if text is not None else float(num)
            if isinstance(value, float) and value == int(value):
                value = int(value)
            docs[pid].specs[key] = value
            docs[pid].spec_labels.append((label, value, unit))
    docs_list = list(docs.values())
    for doc in docs_list:
        doc.specs["brand"] = doc.brand
    return docs_list
