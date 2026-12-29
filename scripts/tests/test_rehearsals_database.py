"""What the rehearsals read from the database (SHOP-091), against a real, throwaway PostgreSQL container (needs Docker): a payment, an
order, a stock movement or a piece of stock too much must reach the result. The tables here have no unique keys, so that it can exist."""

from __future__ import annotations

import contextlib
import io
import sys
import unittest
from collections.abc import Callable
from pathlib import Path
from typing import Any
from unittest import mock

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parent)]
from cluster_proofs import changes, migrations
from cluster_proofs.core import Report
from monitoring import causes, metrics_values
from rehearsals import books
from rehearsals.ledger import Attempt
from test_watchdog_account import Postgres

WHO = "proof-a@example.test"
SHOP = f"""CREATE TABLE users (id int, email text); INSERT INTO users VALUES (1, '{WHO}');
CREATE TABLE products (id int, status text); INSERT INTO products VALUES (1, 'active'), (2, 'active'), (3, 'draft');
CREATE TABLE inventory_items (product_id int, on_hand int); INSERT INTO inventory_items VALUES (1, 100), (2, 50), (3, 900);
CREATE TABLE orders (id int, user_id int, idempotency_key text, order_number text, status text, total_cents int);
CREATE TABLE simulated_payments (id serial, order_id int, outcome text, amount_cents int);
CREATE TABLE order_status_events (id serial, order_id int, status text);
CREATE TABLE order_items (id serial, order_id int, product_id int, quantity int);
CREATE TABLE inventory_movements (id serial, order_id int, product_id int, delta int, reason text);"""
ORDER = """INSERT INTO orders VALUES ({0}, 1, 'key', 'N1', 'paid', 1500); INSERT INTO simulated_payments (order_id, outcome, amount_cents) VALUES ({0}, 'approved', 1500);
INSERT INTO order_status_events (order_id, status) VALUES ({0}, 'pending_payment'), ({0}, 'paid'); INSERT INTO order_items (order_id, product_id, quantity) VALUES ({0}, 1, 1);
INSERT INTO inventory_movements (order_id, product_id, delta, reason) VALUES ({0}, 1, -1, 'sale'); UPDATE inventory_items SET on_hand = on_hand - 1 WHERE product_id = 1;"""


class UserTests(unittest.TestCase):
    """`eshop` belongs to the migration role, which could leave a function there: the superuser never signs in to it."""

    def users(self, call: Callable[[Any], object]) -> list[tuple[str, str]]:
        seen: list[tuple[str, str]] = []

        def kubectl(*args: str, **_: object) -> Any:
            words = [part for arg in args for part in arg.split("=", 1)]
            user, database = (next(words[n + 1] for n, word in enumerate(words) if word in names) for names in (("-U", "--username"), ("-d", "--dbname")))
            seen.append((user, database))
            return mock.Mock(stdout="1")

        call(mock.Mock(kubectl=kubectl))
        return seen

    def test_who_signs_in(self) -> None:
        for call in (lambda t: changes.psql(t, "select 1"), lambda t: migrations.admin(t, "select 1"), lambda t: causes.sql(t, "SELECT 1"),
                     lambda t: metrics_values.sql(t, "SELECT count(*) FROM jobs")):  # fmt: skip
            self.assertEqual(self.users(call), [("eshop_migrator", "eshop")])
        about_the_server = [statement for _, _, statement, _ in metrics_values.AGREE if "pg_stat_activity" in statement]
        self.assertEqual(self.users(lambda t: metrics_values.sql(t, about_the_server[0])), [("postgres", "postgres")])


class DatabaseTests(unittest.TestCase):
    database: Postgres

    @classmethod
    def setUpClass(cls) -> None:
        cls.database = Postgres(watchdog=False)
        cls.addClassCleanup(Postgres.docker, "rm", "-f", "-v", cls.database.id)

    def judged(self, change: str, seen: tuple[int, ...] = (0, 200)) -> str:
        """One order that was told after a lost answer, and then this change. Returns what is wrong, or nothing."""
        self.database.sql("DROP SCHEMA public CASCADE; CREATE SCHEMA public;" + SHOP)
        report = Report()
        told = Attempt(WHO, "key", 1, "approved", 1500, list(seen), "N1", "paid")
        with mock.patch.object(books, "psql", lambda _, sql, __: self.database.sql(sql)), contextlib.redirect_stdout(io.StringIO()):
            ledger = books.Books(mock.Mock(), "eshop")
            self.assertEqual((ledger.products, ledger.before), ([1, 2], {1: 100, 2: 50}))
            self.database.sql(ORDER.format(1) + change)
            ledger.prove(report, "x", [told], [WHO])
        self.assertEqual(len(report.checks), 2)
        return "; ".join(f"{check.name}: {check.detail}" for check in report.failed)

    def test_the_watched_changes_need_no_superuser(self) -> None:
        """`proofs` writes down every change of a cart in a schema of its own."""
        self.database.sql("DROP SCHEMA public CASCADE; CREATE SCHEMA public; GRANT ALL ON SCHEMA public TO eshop_migrator; GRANT USAGE ON SCHEMA public TO eshop_app")
        as_owner = ["exec", "-i", self.database.id, "psql", "-U", "eshop_migrator", "-d", "eshop", "-v", "ON_ERROR_STOP=1", "-Atq"]
        tables = "CREATE TABLE carts (id int, user_id int); INSERT INTO carts VALUES (1, 7); CREATE TABLE cart_items (cart_id int, product_id int, quantity int);"
        rights = "GRANT INSERT ON cart_items TO eshop_app;"
        self.database.docker(*as_owner, stdin=tables + rights + changes.WATCH)
        self.database.sql("SET ROLE eshop_app; INSERT INTO cart_items VALUES (1, 5, 2)")
        self.assertEqual(self.database.docker(*as_owner, stdin="SELECT * FROM proof.cart_log"), "7|5|2")
        self.database.docker(*as_owner, stdin="set client_min_messages = warning; drop schema proof cascade;")
        kinds = "SELECT count(*) FILTER (WHERE backend_type IS NULL) > 0 FROM pg_stat_activity"
        self.assertEqual((self.database.docker(*as_owner, stdin=kinds), self.database.sql(kinds, "postgres")), ("t", "f"))  # why one question stays his

    def test_what_is_there_once_passes(self) -> None:
        self.assertEqual(self.judged(""), "")

    def test_a_rehearsal_without_a_lost_answer_proves_too_little(self) -> None:
        self.assertEqual(self.judged("", (201,)), "that includes orders whose answer was lost: ")

    def test_whatever_is_there_twice_or_missing_fails(self) -> None:
        for change, expected in (
            ("INSERT INTO simulated_payments (order_id, outcome, amount_cents) VALUES (1, 'approved', 1500)", "payments [('approved', 1500), ('approved', 1500)]"),
            ("DELETE FROM simulated_payments", "payments []"),
            (ORDER.format(2), "stored 2 times"),
            ("DELETE FROM orders", "told, but not stored"),
            ("INSERT INTO inventory_movements (order_id, product_id, delta, reason) VALUES (1, 1, -1, 'sale'); UPDATE inventory_items SET on_hand = 98 WHERE product_id = 1",
             "stock [(1, -1, 'sale'), (1, -1, 'sale')]"),
            ("UPDATE inventory_items SET on_hand = 98 WHERE product_id = 1", "product 1: 100 before, -1 by orders, 98 after"),
            ("UPDATE inventory_items SET on_hand = 49 WHERE product_id = 2", "product 2: 50 before, 0 by orders, 49 after"),
            ("INSERT INTO order_items (order_id, product_id, quantity) VALUES (1, 1, 1)", "items [(1, 1), (1, 1)]"),
            ("INSERT INTO order_status_events (order_id, status) VALUES (1, 'paid')", "status paid after"),
        ):  # fmt: skip
            with self.subTest(change):
                self.assertIn(expected, self.judged(change))


if __name__ == "__main__":
    unittest.main()
