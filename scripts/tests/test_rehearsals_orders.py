"""The ledger of the failure rehearsals (SHOP-091) notices lost, doubled and wrong orders, and shoppers behave as the
storefront does. Without a cluster: a small shop in memory answers, and loses answers when told to."""

from __future__ import annotations

import sys
import time
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cluster_proofs.core import Report
from rehearsals import ledger, shoppers
from rehearsals.ledger import Attempt, Order

PRODUCT = 7
PRICE = 1500


class Shop:
    """The answers of the real API for one customer. `plan` says what happens to the next requests that place an order:
    `ok`, `lost` (stored, but the answer is a 502), `down` (not stored, 503) or `out` (signed out, 401)."""

    def __init__(self, *plan: str, remembers: bool = True) -> None:
        self.plan, self.remembers = list(plan), remembers
        self.orders: list[Order] = []
        self.stock, self.sign_ins, self.keys = 100, 0, list[str]()
        self.cart: set[int] = set()
        self.browser = self  # one object plays the customer and the browser
        self.email, self.csrf, self.tokens = "proof-a@example.test", "", list[int]()  # tokens: answers instead of a token

    def sign_in(self) -> int:
        self.sign_ins += 1
        return 200

    def call(self, method: str, path: str, body: Any = None, **headers: str) -> tuple[int, Any, dict[str, str]]:
        if method == "GET":
            status = self.tokens.pop(0) if self.tokens else 200
            return status, {"csrf_token": "t"} if status == 200 else None, {}
        if method in ("PUT", "DELETE"):
            self.cart ^= {int(path.rsplit("/", 1)[1])} if method == "DELETE" else {int(path.rsplit("/", 1)[1])} - self.cart
            lines = [{"product": {"product_id": product}} for product in sorted(self.cart)]
            return 200, {"lines": lines, "shipping_options": [{"method": "standard", "total_cents": PRICE * len(lines)}]}, {}
        key, what = headers["Idempotency_Key"], self.plan.pop(0) if self.plan else "ok"
        self.keys.append(key)
        if what in ("down", "out"):
            return (503 if what == "down" else 401), {"code": "x"}, {}
        old = next((order for order in self.orders if order.key == key and self.remembers), None)
        order = old or self.place(key, body["payment_outcome"])
        if what == "lost":
            return 502, None, {}
        return (200 if old else 201), {"order_number": order.number, "status": order.status, "total_cents": order.total}, {}

    def leave(self, method: str, path: str, body: Any, **headers: str) -> None:
        self.call(method, path, body, **headers)

    def place(self, key: str, outcome: str) -> Order:
        paid = outcome == "approved"
        status = "paid" if paid else "payment_failed"
        items, total = [(product, 1) for product in sorted(self.cart)], PRICE * len(self.cart)
        moved = [(product, -1, "sale") for product, _ in items] if paid else []
        self.stock -= sum(product == PRODUCT for product, _, _ in moved)
        if paid:
            self.cart = set()
        order = Order(self.email, key, f"N{len(self.orders)}", status, total, [(outcome, total)], ["pending_payment", status], items, moved)
        self.orders.append(order)
        return order


def shopper(shop: Shop) -> shoppers.Shopper:
    return shoppers.Shopper(shop, [PRODUCT], pause=0)  # type: ignore[arg-type]


def judged(shop: Shop, attempts: list[Attempt]) -> list[str]:
    return ledger.problems(attempts, shop.orders, {PRODUCT: 100}, {PRODUCT: shop.stock})


class ShopperTests(unittest.TestCase):
    def test_a_lost_answer_is_repeated_with_the_same_key(self) -> None:
        shop = Shop("lost", "down", "ok")
        buyer = shopper(shop)
        buyer.buy()
        self.assertEqual((len(set(shop.keys)), len(shop.orders)), (1, 1))
        self.assertEqual((buyer.attempts[0].seen, buyer.attempts[0].number), ([502, 503, 200], "N0"))
        self.assertEqual(judged(shop, buyer.attempts), [])
        self.assertEqual(ledger.summary(buyer.attempts, shop.orders)["stored although the answer was lost"], 1)

    def test_a_signed_out_customer_signs_in_and_repeats(self) -> None:
        shop = Shop("out", "ok")
        buyer = shopper(shop)
        buyer.buy()
        self.assertEqual((shop.sign_ins, len(set(shop.keys)), buyer.attempts[0].told), (1, 1, True))

    def test_without_a_token_nothing_is_sent(self) -> None:
        shop = Shop()
        buyer = shopper(shop)
        shop.tokens = [503]
        buyer.buy()
        self.assertEqual((buyer.attempts, [answer.status for answer in buyer.answers]), ([], [503]))

    def test_after_a_declined_order_only_the_next_product_is_bought(self) -> None:
        shop = Shop()
        buyer = shoppers.Shopper(shop, [PRODUCT, 8, 9], pause=0)  # type: ignore[arg-type]
        for _ in range(6):
            buyer.buy()
        self.assertEqual([len(order.items) for order in shop.orders], [1] * 6)

    def test_every_answer_that_is_no_success_is_written_down_with_its_time_and_path(self) -> None:
        """Afterwards somebody has to be able to say what a customer saw, and when."""
        report, crowd = Report(), shoppers.Shoppers(mock.Mock(), Report(), [1], 0)
        crowd.report, crowd.threads = report, []
        now = time.monotonic()
        person = mock.Mock(answers=[shoppers.Answer(now, 200, "GET", "/a"), shoppers.Answer(now + 1, 503, "POST", "/api/v1/orders")])
        crowd.people = [person]
        crowd.aside.append(shoppers.Answer(now - 1, 0, "POST", "/reset"))
        crowd.write_down()
        person.answers.append(shoppers.Answer(now + 2, 502, "PUT", "/b"))
        crowd.write_down()
        lines = report.measurements["answers other than 200 and 201"]
        self.assertEqual([line.split(" ", 1)[1] for line in lines], ["0 POST /reset", "503 POST /api/v1/orders", "502 PUT /b"])
        self.assertRegex(lines[0], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3} ")

    def test_an_answer_can_be_lost_on_purpose(self) -> None:
        """Not by luck: with few orders before the failure nobody would have reached the fifth one."""
        shop = Shop()
        buyer = shopper(shop)
        buyer.lose = True
        buyer.buy()
        [attempt] = buyer.attempts
        self.assertEqual((attempt.seen[0], buyer.lose, attempt.told_at > 0), (0, False, True))
        self.assertEqual(ledger.summary(buyer.attempts, shop.orders)["stored although the answer was lost"], 1)

    def test_a_new_customer_starts_without_the_token_from_before_the_sign_in(self) -> None:
        """The session changes with the sign-in; the old token would give one refused request, like an error of the shop."""
        person = mock.Mock(sign_in=mock.Mock(return_value=200))
        person.browser.csrf = "old"
        with mock.patch.object(shoppers, "Customer", return_value=person):
            shoppers.Shoppers(mock.Mock(), Report(), [1], 1)
        self.assertEqual(person.browser.csrf, "")

    def test_some_answers_are_never_asked_for_again(self) -> None:
        shop = Shop(*["lost", "ok"] * 10)
        buyer = shopper(shop)
        for _ in range(12):
            buyer.buy()
        given_up = [attempt for attempt in buyer.attempts if not attempt.told]
        self.assertGreater(len(given_up), 0)
        self.assertEqual(judged(shop, buyer.attempts), [])

    def test_a_finished_order_is_sometimes_sent_again(self) -> None:
        shop = Shop()
        buyer = shopper(shop)
        for _ in range(8):
            buyer.buy()
        self.assertGreater(len(shop.keys), len(shop.orders))
        self.assertEqual((len(shop.orders), judged(shop, buyer.attempts)), (8, []))
        self.assertEqual({order.status for order in shop.orders}, {"paid", "payment_failed"})

    def test_the_third_order_is_sent_twice_like_a_double_click(self) -> None:
        shop = Shop()
        buyer = shopper(shop)
        for _ in range(3):
            buyer.buy()
        self.assertEqual([shop.keys.count(attempt.key) for attempt in buyer.attempts], [1, 1, 2])
        self.assertEqual(len(shop.orders), 3)

    def test_an_order_without_a_look_at_the_answer_is_found_again(self) -> None:
        shop = Shop()
        buyer = shopper(shop)
        for _ in range(15):
            buyer.buy()
        counts = ledger.summary(buyer.attempts, shop.orders)
        self.assertEqual((counts["stored although the answer was lost"], counts["given up, stored"], len(shop.orders)), (2, 1, 15))
        self.assertEqual(judged(shop, buyer.attempts), [])

    def test_a_shop_that_forgets_keys_is_noticed(self) -> None:
        shop = Shop("lost", "ok", remembers=False)
        buyer = shopper(shop)
        buyer.buy()
        self.assertIn("stored 2 times", " ".join(judged(shop, buyer.attempts)))


class LedgerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.shop = Shop()
        self.buyer = shopper(self.shop)
        for _ in range(4):
            self.buyer.buy()
        self.assertEqual(judged(self.shop, self.buyer.attempts), [])

    def found(self) -> str:
        return " ".join(judged(self.shop, self.buyer.attempts))

    def paid(self) -> Order:
        return next(order for order in self.shop.orders if order.status == "paid")

    def test_a_lost_order(self) -> None:
        self.shop.orders.remove(self.paid())
        self.assertIn("told, but not stored", self.found())

    def test_a_second_or_missing_payment(self) -> None:
        self.paid().payments *= 2
        self.assertIn("payments", self.found())
        self.paid().payments = []
        self.assertIn("payments", self.found())

    def test_stock_taken_twice_or_not_at_all(self) -> None:
        self.paid().moved *= 2
        self.assertIn("stock", self.found())
        self.paid().moved = []
        self.assertIn("stock", self.found())

    def test_stock_that_no_movement_explains(self) -> None:
        self.shop.stock -= 1
        self.assertIn(f"product {PRODUCT}: 100 before", self.found())

    def test_another_total_status_or_number_than_told(self) -> None:
        for name, value in (("total", 1), ("status", "payment_failed"), ("number", "other")):
            order = self.paid()
            old = getattr(order, name)
            setattr(order, name, value)
            self.assertIn("differs from what was told", self.found(), name)
            setattr(order, name, old)

    def test_everything_else_that_belongs_to_an_order(self) -> None:
        for name, value, text in (
            ("payments", [("declined", PRICE)], "payments"), ("payments", [("approved", PRICE + 1)], "payments"),
            ("items", [(PRODUCT, 2)], "items"), ("items", [(PRODUCT + 1, 1)], "items"), ("items", [], "items"),
            ("events", ["paid"], "status paid after"), ("events", ["pending_payment", "paid", "paid"], "status paid after"),
            ("moved", [(PRODUCT, -2, "sale")], "stock"), ("moved", [(PRODUCT, -1, "adjustment")], "stock"), ("moved", [(PRODUCT + 1, -1, "sale")], "stock"),
        ):  # fmt: skip
            with self.subTest(name, value=value):
                order = self.paid()
                old = getattr(order, name)
                setattr(order, name, value)
                self.assertIn(f"order {order.number}: {text}", self.found())
                setattr(order, name, old)

    def test_the_same_key_with_another_order(self) -> None:
        self.shop.remembers = False
        attempt = next(attempt for attempt in self.buyer.attempts if attempt.status == "paid")
        with self.assertRaisesRegex(RuntimeError, f"the same key gave the orders {attempt.number} and N4"):
            self.buyer.send(attempt)

    def test_a_refused_attempt_must_not_be_stored(self) -> None:
        self.buyer.attempts[0].number, self.buyer.attempts[0].refused = "", "cart_changed"
        self.assertIn("refused, but stored", self.found())

    def test_an_order_that_nobody_placed(self) -> None:
        self.shop.cart = {PRODUCT}
        self.shop.place("k" * 20, "approved")
        self.assertIn("nobody placed", self.found())


if __name__ == "__main__":
    unittest.main()
