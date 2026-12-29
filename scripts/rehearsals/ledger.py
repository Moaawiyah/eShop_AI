"""Compares what customers were told about their orders with what is stored: each paid order exactly once, with one payment
and its stock taken once. Pure functions; books.py reads the database."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field


@dataclass
class Attempt:
    """One order as the customer meant it. Repeating it after an unclear answer uses the same key."""

    customer: str
    key: str
    product: int
    outcome: str  # of the simulated payment, chosen by the customer
    total: int
    seen: list[int] = field(default_factory=list)  # every HTTP status; 0: no answer
    number: str = ""  # what the shop told in the end; empty: refused, or never known
    status: str = ""
    refused: str = ""
    told_at: float = 0.0

    @property
    def told(self) -> bool:
        return bool(self.number)


@dataclass
class Order:
    customer: str
    key: str
    number: str
    status: str
    total: int
    payments: list[tuple[str, int]]
    events: list[str]
    items: list[tuple[int, int]]  # product, quantity
    moved: list[tuple[int, int, str]]  # product, change of the stock, reason


def order_problems(attempt: Attempt, order: Order) -> list[str]:
    """Whether everything that belongs to one stored order is there exactly once."""
    paid = attempt.outcome == "approved"
    status = "paid" if paid else "payment_failed"
    found = []
    if attempt.told and (order.number, order.status, order.total) != (attempt.number, attempt.status, attempt.total):
        found.append(f"differs from what was told: {order.status} {order.total}, told {attempt.status} {attempt.total}")
    if order.payments != [(attempt.outcome, attempt.total)]:
        found.append(f"payments {order.payments}")
    if order.events != ["pending_payment", status] or order.status != status:
        found.append(f"status {order.status} after {order.events}")
    if order.items != [(attempt.product, 1)]:
        found.append(f"items {order.items}")
    if order.moved != ([(attempt.product, -1, "sale")] if paid else []):
        found.append(f"stock {order.moved}")
    return [f"order {order.number}: {text}" for text in found]


def problems(attempts: list[Attempt], orders: list[Order], before: dict[int, int], after: dict[int, int]) -> list[str]:
    stored: dict[tuple[str, str], list[Order]] = defaultdict(list)
    for order in orders:
        stored[order.customer, order.key].append(order)
    found = []
    for attempt in attempts:
        same = stored.pop((attempt.customer, attempt.key), [])
        name = attempt.number or f"key {attempt.key[:8]}"
        if len(same) > 1:
            found.append(f"{name}: stored {len(same)} times")
        if attempt.refused and same:
            found.append(f"{name}: refused, but stored")
        if attempt.told and not same:
            found.append(f"{name}: told, but not stored")
        found += [text for order in same for text in order_problems(attempt, order)]
    found += [f"order {order.number}: nobody placed it" for rest in stored.values() for order in rest]
    moved: Counter[int] = Counter()
    for order in orders:
        for product, change, _ in order.moved:
            moved[product] += change
    found += [f"product {product}: {count} before, {moved[product]} by orders, {after.get(product)} after"
              for product, count in before.items() if count + moved[product] != after.get(product)]  # fmt: skip
    return found


def unclear(status: int) -> bool:
    """The order may exist, as in frontend/src/lib/commerce/idempotency.ts."""
    return status in (0, 429) or status >= 500


def summary(attempts: list[Attempt], orders: list[Order]) -> dict[str, int]:
    keys = {(order.customer, order.key) for order in orders}
    open_ones = [a for a in attempts if not a.told and not a.refused]
    return {
        "attempts": len(attempts),
        "told": sum(a.told for a in attempts),
        "refused": sum(bool(a.refused) for a in attempts),
        "with an unclear answer": sum(any(map(unclear, a.seen)) for a in attempts),
        # The first clear answer was 200, not 201: the order was there already.
        "stored although the answer was lost": sum(
            a.told and unclear(a.seen[0]) and next(s for s in a.seen if s in (200, 201)) == 200 for a in attempts),
        "given up, stored": sum((a.customer, a.key) in keys for a in open_ones),
        "given up, not stored": sum((a.customer, a.key) not in keys for a in open_ones),
    }  # fmt: skip
