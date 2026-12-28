"""The live proof of the three metrics Services (SHOP-089, docs/SECURITY.md 16.1) without a cluster: what it asks, and that it
notices what it should. Its part about rights runs against a real API server in tests/admission."""

from __future__ import annotations

import contextlib
import io
import sys
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cluster_proofs.core import Report
from gitops.source import Refused
from monitoring import contract, metrics_access, metrics_values, proofs, stack

PLACES = {"proof-stranger": "eshop", "proof-talker": "monitoring", "proof-outsider": metrics_access.OUTSIDE}
PODS = {"items": [{"status": {"podIP": "10.244.0.9"}}]}
CLEAN = '# HELP eshop_x_total x\n\neshop_x_total{route="/api/v1/products/{slug}",method="GET"} 3\n'


def quietly(proof: Any, *args: Any) -> Report:
    report = Report()
    with contextlib.redirect_stdout(io.StringIO()):
        proof(*args, report)
    return report


class ConnectionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.target = mock.Mock()
        self.target.get.return_value = PODS

    def test_only_the_watchdog_may_connect_and_only_to_the_api(self) -> None:
        paths = metrics_access.paths(self.target, PLACES)
        self.assertEqual([(p.source, p.target) for p in paths if p.allowed], [("deployment/watchdog", "backend-metrics")])
        self.assertEqual(len([p for p in paths if not p.allowed]), 26)
        for name in PLACES:
            self.assertEqual({p.port for p in paths if p.source == name}, {9464, 9465, 9466})

    def test_an_open_connection_or_a_broken_probe_fails(self) -> None:
        def result(change: dict[str, str]) -> set[str]:
            def answers(_: Any, items: list[Any]) -> dict[Any, str]:
                return {p: change.get(p.source, "open" if p.allowed else "closed") for p in items}

            with (mock.patch.object(metrics_access, "strangers", lambda _: contextlib.nullcontext(PLACES)),
                  mock.patch.object(metrics_access, "from_outside"), mock.patch.object(metrics_access, "probe", answers),
                  mock.patch.object(metrics_access, "answer", return_value=CLEAN)):  # fmt: skip
                return {check.name.split()[0] for check in quietly(metrics_access.prove_connections, self.target).failed}

        self.assertEqual(result({}), set())
        self.assertEqual(result({"proof-stranger": "open"}), {"proof-stranger"})
        self.assertEqual(result({"deployment/worker": "probe failed: no such pod"}), {"worker"})
        self.assertEqual(result({"proof-talker": "closed"}), {"proof-talker"})  # its control is closed too: nothing is proven


class NumberTests(unittest.TestCase):
    def test_the_named_metrics_exist_in_their_process(self) -> None:
        for job, names in metrics_values.ABOVE_ZERO.items():
            served = {m.name for m in getattr(contract.catalog(), metrics_values.GROUPS[job][1])}
            self.assertLessEqual({name.removesuffix("_count") for name in names}, served)
        for expression in (metrics_values.VISITED, metrics_values.SERIES, metrics_values.FINISHED, *(item[1] for item in metrics_values.AGREE)):
            self.assertEqual(contract.problems(expression, contract.application()), [])

    def test_private_content_is_found(self) -> None:
        self.assertEqual(metrics_values.unusual(CLEAN), [])
        for value in ("ada@example.com", "a?token=x", "https://x.test", "1234567", "3f2a9c0de41b77aa", "x" * 81):
            self.assertEqual(metrics_values.unusual(f'eshop_x_total{{route="{value}"}} 1'), [value])

    def test_a_marker_a_secret_or_too_many_samples_fail(self) -> None:
        def failed(text: str, samples: float = 100) -> int:
            with (mock.patch.object(metrics_values, "answer", return_value=text), mock.patch.object(metrics_values, "number", return_value=samples),
                  mock.patch.object(metrics_values, "secrets", return_value=["a-password-of-20"])):  # fmt: skip
                return len(quietly(metrics_values.prove_content, None).failed)

        self.assertEqual(failed(CLEAN), 0)
        self.assertEqual(failed(CLEAN + 'eshop_y{tool="Quokka"} 1'), 3)
        self.assertEqual(failed(CLEAN + 'eshop_y{tool="a-password-of-20"} 1'), 3)
        self.assertEqual(failed(""), 3)
        self.assertEqual(failed(CLEAN, 15_000), 3)

    def test_a_number_that_postgresql_does_not_confirm_fails(self) -> None:
        for asked, wrong in ((7, 0), (12, len(metrics_values.AGREE))):
            with (mock.patch.object(metrics_values, "number", return_value=7.0), mock.patch.object(metrics_values, "sql", return_value=asked),
                  mock.patch.object(metrics_values.stack, "query", return_value=[1]),
                  mock.patch.object(metrics_values, "wait_until", lambda check, *_: check())):  # fmt: skip
                self.assertEqual(len(quietly(metrics_values.prove_against_sql, None).failed), wrong)

    def test_it_needs_the_shop_and_its_monitoring(self) -> None:
        with mock.patch.object(stack, "exists", return_value=False), self.assertRaises(Refused):
            proofs.prove_services(mock.Mock())


if __name__ == "__main__":
    unittest.main()
