"""Deterministic relevance judgements and ranking metrics (SHOP-072 benchmark).

Grade 2: product is in one of the query's categories and meets every condition. Grade 1: in
a category but fails a condition (only queries with conditions have grade 1). Hard filters
(budget, availability) decide which products may be returned and judged at all.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

from corpus import Doc

SELLABLE = ("in_stock", "low_stock")
K = 10


def holds(spec: dict[str, Any], condition: list[Any]) -> bool:
    key, op, expected = condition
    value = spec.get(key)
    if value is None:
        return False
    if op == "eq":
        return bool(value == expected)
    if op == "in":
        return value in expected
    if op == "ge":
        return bool(value >= expected)
    if op == "le":
        return bool(value <= expected)
    raise ValueError(op)


def passes_filters(doc: Doc, query: dict[str, Any]) -> bool:
    budget = query["budget_usd"]
    return doc.availability in SELLABLE and (budget is None or doc.price_cents <= budget * 100)


def grade(doc: Doc, query: dict[str, Any]) -> int:
    if not passes_filters(doc, query) or doc.category not in query["categories"]:
        return 0
    return 2 if all(holds(doc.specs, c) for c in query["conditions"]) else 1


def recall_at_k(ranked: Sequence[int], grades: dict[int, int]) -> float:
    relevant = {i for i, g in grades.items() if g == 2}
    if not relevant:
        return math.nan
    hit = len(relevant.intersection(ranked[:K]))
    return hit / min(K, len(relevant))


def precision_at_k(ranked: Sequence[int], grades: dict[int, int]) -> float:
    """Fully relevant products among the top K, divided by K (an empty list scores 0)."""
    if not any(g == 2 for g in grades.values()):
        return math.nan
    return sum(grades.get(i, 0) == 2 for i in ranked[:K]) / K


def ndcg_at_k(ranked: Sequence[int], grades: dict[int, int]) -> float:
    def dcg(values: Sequence[int]) -> float:
        return sum((2**g - 1) / math.log2(rank + 2) for rank, g in enumerate(values))

    ideal = dcg(sorted(grades.values(), reverse=True)[:K])
    if ideal == 0:
        return math.nan
    return dcg([grades.get(i, 0) for i in ranked[:K]]) / ideal


def mrr(ranked: Sequence[int], grades: dict[int, int]) -> float:
    for rank, product_id in enumerate(ranked[:K], 1):
        if grades.get(product_id, 0) == 2:
            return 1 / rank
    return 0.0


def percentile(values: Sequence[float], q: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, math.ceil(q * len(ordered)) - 1)]
