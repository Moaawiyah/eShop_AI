"""The judgement of the load in the cluster proofs (SHOP-086): what counts as a lost page, a lost or doubled change,
and an honest "not ready". The proofs themselves need the cluster (`scripts/cluster.sh proofs`)."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cluster_proofs import resources
from cluster_proofs.changes import Outcome
from cluster_proofs.core import Report, Target
from cluster_proofs.evidence import MOST, Evidence, failed_reads

ID = "7fdd78" + "0" * 26


def line(pod: str, second: float, event: str, **fields: object) -> str:
    entry = {"timestamp": f"2026-12-28T01:01:{second:06.3f}Z", "event": event, **fields}
    return f"[pod/{pod}/backend] {json.dumps(entry)}"


def refused(pod: str = "a", second: float = 23.3, status: int = 503) -> str:
    return line(pod, second, "request completed", correlation_id=ID, route="/health/ready", status_code=status)


def failed(pod: str = "a", second: float = 23.2) -> str:
    return line(pod, second, "Database readiness check failed", correlation_id="another request of the same check")


class PageTests(unittest.TestCase):
    def test_a_page_without_its_content_is_not_an_answer(self) -> None:
        good = b'<a href="/p/phone">'
        self.assertEqual(resources.answer("/", 200, good), "200")
        for body in (good + b"Products could not be loaded right now", good + b'<template data-dgst="1">', b"<main></main>"):
            self.assertNotEqual(resources.answer("/", 200, body), "200")
        self.assertEqual(resources.answer("/status", 200, b"Backend not ready"), resources.NOT_READY)
        self.assertEqual(resources.answer("/", 502, b""), "502")


class NotReadyTests(unittest.TestCase):
    def test_the_failed_check_of_the_same_pod_explains_it(self) -> None:
        self.assertTrue(resources.explained("\n".join(["not JSON", refused(), failed()]), ID))

    def test_everything_else_stays_a_failure(self) -> None:
        cases = {
            "no log": [],
            "no failed check": [refused()],
            "check of another pod": [refused(), failed("b")],
            "check long before": [refused(), failed(second=3)],
            "this request was answered well": [refused(status=200), failed()],
            "the pod was stopping": [refused(), failed(), line("a", 23.1, "Readiness withdrawn")],
        }
        for name, lines in cases.items():
            with self.subTest(name):
                self.assertFalse(resources.explained("\n".join(lines), ID))


class EvidenceTests(unittest.TestCase):
    def test_only_failed_and_repeated_reads_with_known_fields(self) -> None:
        lines = [{"level": "ERROR", "event": "backend read failed", "timed_out": True, "cookie": "x"},
                 {"level": "INFO", "event": "backend read repeated"}, {"level": "INFO", "event": "ready"}]  # fmt: skip
        found = failed_reads("\n".join(["no JSON", *map(json.dumps, lines)]))
        self.assertEqual(found, [{"level": "ERROR", "event": "backend read failed", "timed_out": True}, lines[1]])

    def test_it_never_breaks_the_proof_and_stops_after_some_cases(self) -> None:
        report = Report()
        evidence = Evidence(Target("no-such-cluster", 1, Path("/nonexistent")), report, "phase")
        for _ in range(MOST + 2):
            evidence.last = float("-inf")
            evidence.take("502", ID)
        self.assertEqual(len(report.measurements["evidence"]), MOST)
        self.assertIn("not available", report.measurements["evidence"][0]["_dns"])


class OutcomeTests(unittest.TestCase):
    def problems(self, answers: list[int], happened: int) -> list[str]:
        outcome = Outcome()
        outcome.answers["change"] += answers
        outcome.happened["change"] = happened
        return outcome.problems(200)

    def test_what_the_answers_allow(self) -> None:
        for answers, happened in (([200], 1), ([200, 200], 2), ([502], 0), ([502], 1), ([0], 1), ([409], 0), ([200, 502], 2)):
            with self.subTest(answers=answers, happened=happened):
                self.assertEqual(self.problems(answers, happened), [])

    def test_lost_and_doubled_changes(self) -> None:
        for answers, happened in (([200], 0), ([200], 2), ([502], 2), ([409], 1), ([], 1), ([200, 502], 0), ([200, 502], 3)):
            with self.subTest(answers=answers, happened=happened):
                self.assertEqual(len(self.problems(answers, happened)), 1)

    def test_the_summary_counts_what_happened_without_an_answer(self) -> None:
        outcome = Outcome()
        outcome.answers["a"], outcome.answers["b"] = [200], [502]
        outcome.happened.update(["a", "b"])
        self.assertEqual(outcome.summary(200), {"requests": 2, "statuses": {"200": 1, "502": 1}, "happened": 2,
                                                "happened_without_answer": 1})  # fmt: skip


if __name__ == "__main__":
    unittest.main()
