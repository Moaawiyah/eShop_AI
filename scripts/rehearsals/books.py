"""Reads orders, stock and mails from the database and from Mailpit, in either namespace: `eshop-proofs` for the failures,
`eshop` for the rollback of the real deployment."""

from __future__ import annotations

import json
import re
from collections import Counter
from typing import Any

from cluster_proofs.changes import psql
from cluster_proofs.core import Report, Target, wait_until

from gitops.source import Refused

from .ledger import Attempt, Order, problems, summary

PRODUCTS = """select json_agg(product_id) from (select i.product_id from inventory_items i join products p on p.id = i.product_id
    where p.status = 'active' order by i.on_hand desc, i.product_id limit 3) s"""
STOCK = "select json_object_agg(product_id, on_hand) from inventory_items where product_id in ({})"
ORDERS = """select coalesce(json_agg(json_build_object('customer', u.email, 'key', o.idempotency_key, 'number', o.order_number,
    'status', o.status, 'total', o.total_cents,
    'payments', (select coalesce(json_agg(json_build_array(outcome, amount_cents) order by id), '[]') from simulated_payments where order_id = o.id),
    'events', (select coalesce(json_agg(status order by id), '[]') from order_status_events where order_id = o.id),
    'items', (select coalesce(json_agg(json_build_array(product_id, quantity) order by id), '[]') from order_items where order_id = o.id),
    'moved', (select coalesce(json_agg(json_build_array(product_id, delta, reason) order by id), '[]') from inventory_movements where order_id = o.id)
    )), '[]') from orders o join users u on u.id = o.user_id where u.email in ({})"""
MAILS = """select coalesce(json_object_agg(status, n), '{}') from
    (select status, count(*) n from notifications where channel = 'email' group by status) s"""
EMAIL = re.compile(r"[a-z0-9-]+@example\.test")
TITLES = ("Reset your eShop password", "Your eShop password was changed")  # the alerts arrive in the same Mailpit


class Books:
    """The state before; `prove` compares it with the state after."""

    def __init__(self, target: Target, namespace: str) -> None:
        self.target, self.namespace = target, namespace
        if not psql(target, PRODUCTS, namespace).strip():
            raise Refused(f"the shop has no products: kubectl -n {namespace} exec deployment/backend -- python -m app.seed demo")
        self.products: list[int] = self.read(PRODUCTS)
        self.before = self.stock()

    def read(self, sql: str) -> Any:
        return json.loads(psql(self.target, sql, self.namespace))

    def stock(self) -> dict[int, int]:
        found = self.read(STOCK.format(",".join(map(str, self.products))))
        return {int(product): count for product, count in found.items()}

    def orders(self, customers: list[str]) -> list[Order]:
        if not customers or not all(EMAIL.fullmatch(email) for email in customers):
            raise ValueError("not the address of a proof customer")
        rows = self.read(ORDERS.format(",".join(f"'{email}'" for email in customers)))
        return [Order(**row | {name: [tuple(part) for part in row[name]] for name in ("payments", "items", "moved")}) for row in rows]

    def prove(self, report: Report, proof: str, attempts: list[Attempt], customers: list[str]) -> None:
        orders = self.orders(customers)
        found = problems(attempts, orders, self.before, self.stock())
        counts = summary(attempts, orders)
        report.measurements[f"{proof}: orders"] = counts
        text = ", ".join(f"{name} {number}" for name, number in counts.items() if number)
        report.add(proof, "each paid order exists once, with one payment and its stock", bool(counts["told"]) and not found, "; ".join(found[:3]) or text)
        report.add(proof, "that includes orders whose answer was lost", counts["stored although the answer was lost"] > 0)

    def subjects(self) -> list[str]:
        """Of all mails in Mailpit, those about alerts included."""
        run = self.target.kubectl("-n", self.namespace, "exec", "deployment/mailpit", "--", "wget", "-qO-",
                                  "http://127.0.0.1:8025/api/v1/messages?limit=500")  # fmt: skip
        inbox = json.loads(run.stdout)
        if inbox["total"] >= 500:
            raise RuntimeError("Mailpit keeps 500 mails and has dropped some, so they cannot be counted")
        return [message["Subject"] for message in inbox["messages"]]

    def mails(self) -> Counter[str]:
        """Mails by state in the database, and `arrived`: those of the shop in Mailpit."""
        arrived = sum(subject in TITLES for subject in self.subjects())
        return Counter(self.read(MAILS)) + Counter(arrived=arrived)


def mail_problems(before: Counter[str], after: Counter[str], accepted: int, unclear: int) -> list[str]:
    """Every accepted request gives one mail, one without a clear answer at most one, and each mail arrives once."""
    sent, arrived = after["sent"] - before["sent"], after["arrived"] - before["arrived"]
    found = [f"{after[state] - before[state]} mails {state}" for state in ("pending", "failed") if after[state] != before[state]]
    if not accepted <= sent <= accepted + unclear:
        found.append(f"{accepted} accepted and {unclear} unclear requests, but {sent} mails sent")
    if arrived != sent:
        found.append(f"{sent} mails sent, but {arrived} arrived")
    return found


def prove_mails(books: Books, report: Report, proof: str, before: Counter[str], accepted: int, unclear: int, seconds: float) -> None:
    wait_until(lambda: books.mails()["pending"] <= before["pending"], seconds, 2)
    after = books.mails()
    found = mail_problems(before, after, accepted, unclear)
    report.add(proof, "each mail arrives exactly once", bool(accepted) and not found, "; ".join(found) or f"{accepted} accepted, {unclear} unclear")
