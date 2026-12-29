"""Mails, imports and the table of the failure rehearsals (SHOP-091), without a cluster."""

from __future__ import annotations

import contextlib
import io
import json
import sys
import unittest
from collections import Counter
from pathlib import Path
from typing import Any
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cluster_proofs.core import Report
from gitops.source import Refused
from rehearsals import books, imports, mails, work


A, B = ("proof-a@example.test", mails.TITLES["password_reset"]), ("proof-b@example.test", mails.TITLES["password_reset"])


class MailTests(unittest.TestCase):
    """`rows` are notifications (kind, state), `inbox` what arrived (kind, text)."""

    BEFORE = mails.Mails({1: (A, "sent")}, {"old": A})

    def found(self, rows: list[tuple[mails.Kind, str]], inbox: list[tuple[mails.Kind, str]], unclear: int = 0, **before: str) -> str:
        after = mails.Mails(self.BEFORE.stored | dict(enumerate(rows, 2)), self.BEFORE.arrived | {f"m{n}": kind for n, (kind, _) in enumerate(inbox)})
        texts = {f"m{n}": text for n, (_, text) in enumerate(inbox)}
        return "; ".join(mails.problems(self.BEFORE, after, texts, Counter({A: 1, B: 1}), Counter({A: unclear})))

    def test_each_mail_once(self) -> None:
        both = [(A, "sent"), (B, "sent")]
        self.assertEqual(self.found(both, [(A, "1"), (B, "2")]), "")
        self.assertEqual(self.found(both, [(A, "1"), (B, "2")], unclear=1), "")  # that request was not accepted
        self.assertEqual(self.found([*both, (A, "sent")], [(A, "1"), (B, "2"), (A, "3")], unclear=1), "")  # it was, and gave a mail of its own

    def test_one_lost_and_one_doubled_give_the_right_number(self) -> None:
        both = [(A, "sent"), (B, "sent")]
        lost_and_doubled = self.found(both, [(A, "1"), (A, "1")])
        self.assertIn("1 stored, but 0 different", lost_and_doubled)
        self.assertIn("1 arrived more than once", lost_and_doubled)
        same_customer = self.found([*both, (A, "sent")], [(A, "1"), (A, "1"), (B, "2")], unclear=1)
        self.assertIn("1 arrived more than once", same_customer)  # not to be excused by the unclear request
        self.assertIn("2 stored, but 1 different", same_customer)

    def test_lost_waiting_failed_and_unasked_mails(self) -> None:
        both, inbox = [(A, "sent"), (B, "sent")], [(A, "1"), (B, "2")]
        self.assertIn("1 accepted and 0 unclear requests of one customer, but 0 stored", self.found(both[:1], inbox[:1]))
        self.assertIn("but 2 stored", self.found([*both, (B, "sent")], [*inbox, (B, "3")], unclear=1))  # the unclear one was of A
        self.assertIn("1 mails pending", self.found([both[0], (B, "pending")], inbox))
        self.assertIn("1 mails failed", self.found([both[0], (B, "failed")], inbox))
        self.assertIn("1 stored, but 0 different", self.found(both, inbox[:1]))
        self.assertIn("0 stored, but 1 different", self.found(both, [*inbox, (("proof-c@example.test", A[1]), "9")]))

    def test_an_older_mail_must_not_change(self) -> None:
        after = mails.Mails({1: (A, "failed")}, self.BEFORE.arrived)
        self.assertEqual(mails.problems(self.BEFORE, after, {}, Counter(), Counter()), ["an older mail changed"])

    def prove(self, inbox: list[tuple[str, mails.Kind, str]], accepted: int = 1) -> tuple[Report, str]:
        """From the answers of PostgreSQL and Mailpit to the result, as `failures` and the rollbacks call it."""
        rows, report = [[1, *A[:1], "password_reset", "sent"]], Report()
        messages: list[tuple[str, mails.Kind, str]] = []

        def kubectl(*args: str) -> Any:
            asked = [arg.rsplit("/", 1)[1] for arg in args if "/message/" in arg]
            texts = [json.dumps({"ID": name, "Text": text}) for name, _, text in messages if name in asked]
            listed = [{"ID": name, "To": [{"Address": kind[0]}], "Subject": kind[1]} for name, kind, _ in messages]
            return mock.Mock(stdout="\n".join(texts) if asked else json.dumps({"total": len(listed), "messages": listed}))

        book = books.Books.__new__(books.Books)
        book.post = mails.Post(mock.Mock(kubectl=kubectl), "eshop")
        with mock.patch.object(mails, "psql", lambda *_: json.dumps(rows)), contextlib.redirect_stdout(io.StringIO()) as output:
            messages.append(("m1", A, "link-1"))
            before = book.mails()
            messages += inbox
            rows.extend([[2, A[0], "password_reset", "sent"]] if inbox or accepted else [])
            books.prove_mails(book, report, "x", before, Counter({A: accepted} if accepted else {}), Counter(), 0)
        return report, output.getvalue()

    def test_the_result_says_every_number_and_no_text(self) -> None:
        report, output = self.prove([("m2", A, "link-2"), ("alert", ("ops@example.test", "[FIRING:1] X"), "a")])
        self.assertEqual((report.failed, report.measurements["x: mails"]), ([], {"accepted": 1, "unclear": 0, "sent": 1, "arrived": 1, "different": 1}))
        self.assertIn("1 accepted, 0 unclear, 1 sent, 1 arrived, 1 different", output)
        self.assertNotIn("link-", output + str(report.checks))

    def test_a_mail_that_came_twice_or_nothing_asked_for_fails(self) -> None:
        for inbox, accepted in (([("m2", A, "link-2"), ("m3", A, "link-2")], 1), ([], 1), ([("m2", A, "link-2")], 0), ([], 0)):
            self.assertEqual(len(self.prove(inbox, accepted)[0].failed), 1, inbox)

    def test_the_text_counts_and_every_mail_must_come(self) -> None:
        def post(*messages: tuple[str, str]) -> mails.Post:
            return mails.Post(mock.Mock(kubectl=lambda *_: mock.Mock(stdout="".join(json.dumps({"ID": name, "Text": text}) for name, text in messages))), "eshop")

        found = post(("a", "one"), ("b", "one"), ("c", "two")).texts(["a", "b", "c"])
        self.assertEqual((found["a"] == found["b"], found["a"] == found["c"], "one" in str(found)), (True, False, False))
        with self.assertRaisesRegex(RuntimeError, "did not return every mail"):
            post(("a", "one")).texts(["a", "b"])

    def test_a_full_mailbox_is_an_error(self) -> None:
        for total, full in ((499, False), (500, True)):
            post = mails.Post(mock.Mock(kubectl=lambda *_, n=total: mock.Mock(stdout=json.dumps({"total": n, "messages": []}))), "eshop")
            with self.assertRaisesRegex(RuntimeError, "cannot be compared") if full else contextlib.nullcontext():
                self.assertEqual(post.inbox(), [])

    def test_only_a_clear_yes_counts_as_accepted(self) -> None:
        kind = ("proof-a@example.test", mails.TITLES["password_reset"])
        for status, expected in ((202, (1, 0)), (503, (0, 1)), (0, (0, 1)), (429, (0, 1))):
            browser, asked = mock.Mock(csrf="t"), work.Work(mock.Mock())
            browser.call.return_value = (status, None, {})
            with mock.patch.object(work, "Browser", return_value=browser):
                self.assertEqual(asked.ask(kind[0]), status == 202)
            self.assertEqual((asked.accepted[kind], asked.unclear[kind]), expected, status)
        browser.call.return_value = (400, None, {})
        with mock.patch.object(work, "Browser", return_value=browser), self.assertRaisesRegex(RuntimeError, "refused: HTTP 400"):
            work.Work(mock.Mock()).ask(kind[0])

    def test_an_id_that_could_be_an_option_or_a_path_is_refused(self) -> None:
        with self.assertRaisesRegex(RuntimeError, "unexpected ID"):
            mails.Post(mock.Mock(), "eshop").texts(["../x"])


class EmptyShopTests(unittest.TestCase):
    def test_a_shop_without_products_says_how_to_get_some(self) -> None:
        with mock.patch.object(books, "psql", return_value=""), self.assertRaisesRegex(Refused, "app.seed demo"):
            books.Books(mock.Mock(), "eshop")


class ImportTests(unittest.TestCase):
    GOOD = {"status": "succeeded", "products": 50, "names": 50, "history": 0}

    def test_the_proof_fails_with_the_state(self) -> None:
        for change, good in (({}, True), ({"products": imports.ROWS + 1}, False), ({"status": "failed"}, False)):
            running, report = imports.Import.__new__(imports.Import), Report()
            state = {"status": "succeeded", "products": imports.ROWS, "names": imports.ROWS, "history": 0} | change
            with mock.patch.object(running, "state", return_value=state, create=True), contextlib.redirect_stdout(io.StringIO()):
                running.prove(report, "x", 0)
            self.assertEqual((len(report.checks), not report.failed), (1, good), change)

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
