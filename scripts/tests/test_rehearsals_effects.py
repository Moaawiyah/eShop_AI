"""Mails, imports and the table of the failure rehearsals (SHOP-091), without a cluster."""

from __future__ import annotations

import sys
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from gitops.source import Refused
from rehearsals import books, imports


class MailTests(unittest.TestCase):
    BEFORE = Counter(sent=5, arrived=5)

    def found(self, accepted: int = 3, unclear: int = 1, **after: int) -> str:
        return "; ".join(books.mail_problems(self.BEFORE, Counter(after), accepted, unclear))

    def test_each_mail_once(self) -> None:
        self.assertEqual(self.found(sent=8, arrived=8), "")
        self.assertEqual(self.found(sent=9, arrived=9), "")  # the unclear request was accepted as well

    def test_lost_doubled_waiting_and_failed_mails(self) -> None:
        self.assertIn("2 mails sent", self.found(sent=7, arrived=7))
        self.assertIn("5 mails sent", self.found(sent=10, arrived=10))
        self.assertIn("4 arrived", self.found(sent=8, arrived=9))
        self.assertIn("1 mails pending", self.found(sent=8, arrived=8, pending=1))
        self.assertIn("1 mails failed", self.found(sent=8, arrived=8, failed=1))


class EmptyShopTests(unittest.TestCase):
    def test_a_shop_without_products_says_how_to_get_some(self) -> None:
        with mock.patch.object(books, "psql", return_value=""), self.assertRaisesRegex(Refused, "app.seed demo"):
            books.Books(mock.Mock(), "eshop")


class ImportTests(unittest.TestCase):
    GOOD = {"status": "succeeded", "products": 50, "names": 50, "history": 0}

    def test_every_row_once(self) -> None:
        self.assertEqual(imports.problems(self.GOOD, 50), [])

    def test_a_missing_or_doubled_effect(self) -> None:
        for name, value in (("status", "failed"), ("products", 49), ("names", 49), ("history", 1)):
            self.assertEqual(len(imports.problems(self.GOOD | {name: value}, 50)), 1, name)

    def test_the_file_is_accepted_by_the_rules_of_an_import(self) -> None:
        rows = imports.rows("proof-x", 3)
        self.assertEqual(len({row["external_id"] for row in rows}), 3)
        self.assertEqual({type(row["price_cents"]) for row in rows}, {int})


if __name__ == "__main__":
    unittest.main()
