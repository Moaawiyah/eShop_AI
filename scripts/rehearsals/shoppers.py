"""Customers who order through the published port while something is broken. They do what the storefront does
(use-checkout.ts): one key for one order, and the same key again after an unclear answer."""

from __future__ import annotations

import secrets
import threading
import time
from collections import Counter
from datetime import datetime
from itertools import count
from types import TracebackType
from typing import NamedTuple

from cluster_proofs.browser import Browser, Customer
from cluster_proofs.core import Report, Target, wait_until

from .ledger import Attempt, unclear

PAUSE = 6.0  # between two orders of one customer
AGAIN = 2.5  # until an unclear answer is asked for again
OUTCOMES = ("approved", "approved", "declined", "processing_error")
LEAVES = 5  # every fifth order is sent without looking at the answer, as when the connection breaks
GIVES_UP = 3  # every third unclear order is never asked for again
TWICE = 3  # every third order is sent once more after its answer, like a double click
ORDERS = "/api/v1/orders"
LOG = "answers other than 200 and 201"
ADDRESS = {"full_name": "Proof Customer", "line1": "1 Example Street", "city": "Sampletown", "postal_code": "10001", "country_code": "US"}


class Answer(NamedTuple):
    at: float  # time.monotonic()
    status: int  # 0: no answer
    method: str
    path: str


class Shopper:
    def __init__(self, customer: Customer, products: list[int], pause: float = PAUSE) -> None:
        self.customer, self.products, self.pause = customer, products, pause
        self.browser: Browser = customer.browser
        self.attempts: list[Attempt] = []
        self.answers: list[Answer] = []  # of carts and orders, for what customers saw
        self.numbers, self.unclear = count(), 0
        self.mails = 0  # asked for, work.py
        self.stop = threading.Event()
        self.lose = False  # the answer to the next order: Shoppers.lose_answers
        self.closing = 0.0  # after this moment an open order is given up

    def ask(self, method: str, path: str, body: object = None, **headers: str) -> tuple[int, dict[str, object]]:
        """Keeps its CSRF token until it is refused. Without one, the error of that request is all the customer sees."""
        status, answer = 200, None
        if not self.browser.csrf:
            status, answer, _ = self.browser.call("GET", "/api/v1/auth/csrf")
            self.browser.csrf = str(answer["csrf_token"]) if status == 200 else ""
        if status == 200:
            status, answer, _ = self.browser.call(method, path, body, **headers)
        self.answers.append(Answer(time.monotonic(), status, method, path))
        if status in (401, 403):  # signed out, for example because Redis restarted
            self.customer.sign_in()
            self.browser.csrf = ""
        return status, answer if isinstance(answer, dict) else {}

    def fill(self, product: int) -> int | None:
        """One piece of this product and nothing else; a declined order leaves the cart as it was. Returns the total."""
        status, cart = self.ask("PUT", f"/api/v1/cart/items/{product}", {"quantity": 1})
        for line in cart.get("lines", []) if status == 200 else []:  # type: ignore[attr-defined]
            if status == 200 and (other := line["product"]["product_id"]) != product:
                status, cart = self.ask("DELETE", f"/api/v1/cart/items/{other}")
        if status != 200:
            return None
        return next(int(o["total_cents"]) for o in cart["shipping_options"] if o["method"] == "standard")  # type: ignore[attr-defined]

    def buy(self) -> None:
        number = next(self.numbers)
        product = self.products[number % len(self.products)]
        if (total := self.fill(product)) is None:
            return
        self.stop.wait(self.pause)  # at the checkout: a failure that begins now meets the order itself
        attempt = Attempt(self.customer.email, secrets.token_hex(16), product, OUTCOMES[number % len(OUTCOMES)], total)
        self.attempts.append(attempt)
        if self.lose or number % LEAVES == LEAVES - 1:
            self.browser.leave("POST", ORDERS, self.body(attempt), Idempotency_Key=attempt.key)
            attempt.seen.append(0)
            self.unclear += 1
            if self.lose:
                self.lose = False
                time.sleep(min(AGAIN, self.pause))  # the failure begins now: asking again meets it
            elif self.unclear % GIVES_UP == 0:
                return
        while not self.send(attempt):
            first = len(attempt.seen) == 1
            self.unclear += first
            if (first and self.unclear % GIVES_UP == 0) or (self.closing and time.monotonic() > self.closing):
                return
            time.sleep(min(AGAIN, self.pause))
        if attempt.told and number % TWICE == TWICE - 1:
            self.send(attempt)

    @staticmethod
    def body(attempt: Attempt) -> dict[str, object]:
        return {"shipping_address": ADDRESS, "shipping_method": "standard", "payment_outcome": attempt.outcome,
                "expected_total_cents": attempt.total}  # fmt: skip

    def send(self, attempt: Attempt) -> bool:
        """True after a clear answer."""
        status, answer = self.ask("POST", ORDERS, self.body(attempt), Idempotency_Key=attempt.key)
        attempt.seen.append(status)
        if status in (200, 201):
            told = str(answer["order_number"]), str(answer["status"])
            if attempt.told and told != (attempt.number, attempt.status):
                raise RuntimeError(f"the same key gave the orders {attempt.number} and {told[0]}")
            attempt.number, attempt.status = told
            attempt.told_at = attempt.told_at or time.monotonic()
            return True
        if unclear(status) or status in (401, 403):
            return False
        attempt.refused = str(answer.get("code") or status)
        return True


class Shoppers:
    """Order until the `with` block ends; then each finishes its open order."""

    def __init__(self, target: Target, report: Report, products: list[int], number: int = 3) -> None:
        self.people = [Shopper(Customer(target, report), products) for _ in range(number)]
        self.report = report
        self.aside: list[Answer] = []  # to other visitors, work.py
        self.written: set[Answer] = set()
        self.errors: list[Exception] = []
        for person in self.people:
            if person.customer.sign_in() != 200:
                raise RuntimeError("a proof customer cannot sign in")
            person.browser.csrf = ""  # it belonged to the session before

    @property
    def attempts(self) -> list[Attempt]:
        return [attempt for person in self.people for attempt in person.attempts]

    def _run(self, person: Shopper) -> None:
        try:
            while not person.stop.wait(0.1):
                person.buy()
        except Exception as error:  # a thread would swallow it
            self.errors.append(error)

    def __enter__(self) -> Shoppers:
        self.threads = [threading.Thread(target=self._run, args=(person,), daemon=True) for person in self.people]
        for person in self.people:
            person.stop.clear()
            person.closing = 0.0
        for thread in self.threads:
            thread.start()
        return self

    def __exit__(self, kind: type[BaseException] | None, value: BaseException | None, trace: TracebackType | None) -> None:
        for person in self.people:
            person.closing = time.monotonic() + 60
            person.stop.set()
        for thread in self.threads:
            thread.join(150)
        self.write_down()
        if self.errors and kind is None:
            raise RuntimeError("a proof customer stopped early") from self.errors[0]

    def lose_answers(self) -> None:
        """Returns when each customer has sent an order and left without its answer. A failure that begins now finds orders that are
        stored and that nobody knows of; without this it would depend on luck."""
        for person in self.people:
            person.lose = True
        if not wait_until(lambda: bool(self.errors) or not any(person.lose for person in self.people), 60, 0.05) or self.errors:
            raise RuntimeError("the customers could not order before the failure")

    def everyone_ordered(self, since: float, seconds: float) -> float | None:
        """Seconds from `since` until each customer was told a new order; None: not in time."""

        def firsts() -> list[float]:
            return [min((a.told_at for a in p.attempts if a.told_at > since), default=0.0) for p in self.people]

        return round(max(firsts()) - since, 1) if wait_until(lambda: bool(self.errors) or all(firsts()), seconds, 0.5) and all(firsts()) else None

    def seen(self, start: float, end: float) -> Counter[int]:
        return Counter(answer.status for person in self.people for answer in person.answers if start <= answer.at <= end)

    def write_down(self) -> None:
        """Time and path of each error since the last call, for the result file. No names, addresses or keys."""
        every = {answer for person in self.people for answer in person.answers} | set(self.aside)
        new = sorted(answer for answer in every - self.written if answer.status not in (200, 201, 202))
        self.written |= every
        clock = time.time() - time.monotonic()
        self.report.measurements.setdefault(LOG, []).extend(
            f"{datetime.fromtimestamp(clock + a.at).isoformat(timespec='milliseconds')} {a.status} {a.method} {a.path}" for a in new)
