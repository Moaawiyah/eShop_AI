"""The live proof of the three metrics Services (SHOP-089, docs/SECURITY.md 16.1) without a cluster: what it asks, and that it
notices what it should. Its part about rights runs against a real API server in tests/admission."""

from __future__ import annotations

import base64
import contextlib
import io
import json
import random
import re
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from typing import Any
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cluster_proofs.core import Report
from gitops.source import Refused
from monitoring import contract, metrics_access, metrics_private, metrics_strangers, metrics_values, proofs, stack

PLACES = metrics_strangers.PLACES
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
        for name in ("proof-talker", "proof-outsider"):  # its control is closed too: nothing is proven
            self.assertEqual(result({name: "closed"}), {name})

    def test_a_computer_outside_must_reach_the_storefront_and_nothing_else(self) -> None:
        def failed(answers: dict[int, str], here: int = 111) -> list[str]:
            text = "".join(f"{port} {word}\n" for port, word in ({30080: "open", 9464: "TimeoutError", 9465: "TimeoutError", 9466: "TimeoutError"} | answers).items())
            with mock.patch.object(metrics_access, "docker", return_value=text), mock.patch.object(metrics_access.socket, "socket") as own:
                own.return_value.__enter__.return_value.connect_ex.return_value = here
                return [check.name for check in quietly(metrics_access.from_outside, self.target).failed]

        self.assertEqual(failed({}), [])
        self.assertEqual(failed({30080: "TimeoutError"}), ["control: a computer beside the cluster reaches the storefront"])
        self.assertEqual(failed({9465: "open"}), ["a computer beside the cluster -> port 9465 is refused"])
        self.assertEqual(len(failed({}, here=0)), 3)


class NumberTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.target = mock.Mock(state=Path(folder.name))

    def test_the_named_metrics_exist_in_their_process(self) -> None:
        for job, names in metrics_values.ABOVE_ZERO.items():
            served = {m.name for m in getattr(contract.catalog(), metrics_values.GROUPS[job][1])}
            self.assertLessEqual({name.removesuffix("_count") for name in names}, served)
        for expression in (metrics_values.VISITED, metrics_values.SERIES, metrics_values.FINISHED, *(item[1] for item in metrics_values.AGREE)):
            self.assertEqual(contract.problems(expression, contract.application()), [])

    def test_private_content_is_found(self) -> None:
        self.assertEqual(metrics_private.unusual(CLEAN), [])
        for value in ("ada@example.com", "a?token=x", "https://x.test", "1234567", "3f2a9c0de41b77aa", "x" * 81):
            self.assertEqual(metrics_private.unusual(f'eshop_x_total{{route="{value}"}} 1'), [value])

    def test_every_random_id_is_found_in_every_form(self) -> None:
        """An earlier search missed half of all UUIDs: it knew only long runs of digits or of hexadecimal characters."""
        dice = random.Random(89)
        for _ in range(20_000):
            raw = dice.randbytes(16)
            one, code = uuid.UUID(bytes=raw, version=4), base64.b64encode(raw).decode()
            for value in (str(one), one.hex, str(one).upper(), f"/api/v1/orders/{one}", f"cart-{one}", raw[:8].hex(), raw.hex().upper(),
                          base64.urlsafe_b64encode(raw).decode().rstrip("="), code, code.rstrip("="), base64.b32encode(raw).decode().rstrip("=")):  # fmt: skip
                self.assertEqual(metrics_private.unusual(f'eshop_x{{a="{value}"}} 1'), [value])

    def test_what_the_application_really_writes_is_not_private(self) -> None:
        """Every fixed word of the contract, every route of the API and the limits of every histogram."""
        words = {str(value) for labels in contract.application().values() for values in labels.values() for value in values or ()}
        routes = set(json.loads((contract.REPO / "frontend/src/lib/api/openapi.json").read_text(encoding="utf-8"))["paths"])
        self.assertGreater(min(len(words), len(routes)), 50)
        text = "".join(f'eshop_x{{a="{value}"}} 1\n' for value in words | routes)
        self.assertEqual(metrics_private.unusual(text), [])
        self.assertEqual(len(set(re.findall('a="(.*?)"', text))), len(words | routes))

    def test_a_marker_a_secret_or_too_many_samples_fail(self) -> None:
        def failed(text: str, samples: float = 100) -> int:
            with (mock.patch.object(metrics_values, "answer", return_value=text), mock.patch.object(metrics_values, "number", return_value=samples),
                  mock.patch.object(metrics_values, "secrets", return_value=["a-password-of-20"])):  # fmt: skip
                return len(quietly(metrics_values.prove_content, self.target).failed)

        self.assertEqual(failed(CLEAN), 0)
        self.assertEqual(failed(CLEAN + 'eshop_y{tool="Quokka"} 1'), 3)
        self.assertEqual(failed(CLEAN + 'eshop_y{tool="a-password-of-20"} 1'), 6)  # found, and therefore not saved
        self.assertEqual(failed(""), 15)  # three answers: not read, not saved, and each of the three searches
        self.assertEqual(failed(CLEAN, 15_000), 3)

    def test_the_message_says_what_failed(self) -> None:
        def failed(text: str, known: tuple[str, ...] = ("a-password-of-20",)) -> set[str]:
            with (mock.patch.object(metrics_values, "answer", return_value=text), mock.patch.object(metrics_values, "number", return_value=100.0),
                  mock.patch.object(metrics_values, "secrets", return_value=list(known))):  # fmt: skip
                report = quietly(metrics_values.prove_content, self.target)
                self.assertNotIn("a-password-of-20", str(report.checks))
                return {check.name for check in report.failed if not check.name.startswith(("worker", "watchdog"))}

        unsaved = "api: the answer is saved for a later search"
        self.assertEqual(failed(CLEAN + 'eshop_y{tool="quokka"} 1'), {"api: no marker in its answer"})
        self.assertEqual(failed(CLEAN + 'eshop_y{tool="a-password-of-20"} 1'), {"api: no Secret in its answer", unsaved})
        self.assertEqual(failed(CLEAN + 'eshop_y{tool="ada@example.com"} 1'), {"api: no address or ID in its answer"})
        self.assertIn("api: its answer could be read", failed(""))
        unknown = "api: control: a planted Secret is found"
        self.assertEqual(failed(CLEAN, known=()), {"the Secrets of the shop are known, so that they can be searched for", unknown, unsaved})
        with mock.patch.object(metrics_private, "unusual", return_value=[]):  # a search that finds nothing
            self.assertEqual(failed(CLEAN), {f"api: control: a planted {what} is found" for what in metrics_private.PLANTED})

    def test_only_a_crash_of_the_reading_program_is_repeated(self) -> None:
        def fetch(*codes: int) -> tuple[str, int]:
            answers = mock.Mock(side_effect=[mock.Mock(returncode=code, stdout="half an answer" if code else "text") for code in codes])
            return stack.fetch(mock.Mock(kubectl=answers), "prometheus", "http://x"), answers.call_count

        self.assertEqual(fetch(0), ("text", 1))
        self.assertEqual(fetch(139, 139, 0), ("text", 3))
        self.assertEqual(fetch(1, 0), ("", 1))
        self.assertEqual(fetch(*[139] * stack.TRIES, 0), ("", stack.TRIES))

    def test_a_number_that_postgresql_does_not_confirm_fails(self) -> None:
        for asked, wrong in ((7, 0), (12, len(metrics_values.AGREE))):
            with (mock.patch.object(metrics_values, "number", return_value=7.0), mock.patch.object(metrics_values, "sql", return_value=asked),
                  mock.patch.object(metrics_values.stack, "query", return_value=[1]),
                  mock.patch.object(metrics_values, "wait_until", lambda check, *_: check())):  # fmt: skip
                self.assertEqual(len(quietly(metrics_values.prove_against_sql, None).failed), wrong)

    def test_up_has_to_be_1_for_exactly_the_right_address(self) -> None:
        def failed(value: str = "1", *more: str) -> int:
            def query(_: Any, expression: str) -> list[Any]:
                name, _constant = metrics_values.GROUPS[expression.split('"')[1]]
                address = f"{name}.eshop.svc.cluster.local:{metrics_values.services.APPROVED[name].port}"
                return [{"metric": {"instance": instance}, "value": [0, value]} for instance in (address, *more)]

            parts = [mock.patch.object(metrics_values, name) for name in ("prove_traffic", "prove_contract", "prove_against_sql", "prove_content")]
            with mock.patch.object(metrics_values.stack, "query", query), parts[0], parts[1], parts[2], parts[3]:
                return len(quietly(metrics_values.prove, None).failed)

        self.assertEqual((failed(), failed("0"), failed("1", "another:1")), (0, 3, 3))

    def test_one_visit_too_many_a_lost_job_or_a_new_series_fails(self) -> None:
        def failed(visits: int = metrics_values.VISITS, jobs: int = 1, series: int = 0, code: int = 200) -> set[str]:
            state = {metrics_values.VISITED: 500, metrics_values.FINISHED: 7, metrics_values.SERIES: 30, "sql": 7}

            def traffic(_: Any) -> set[int]:
                for key, more in ((metrics_values.VISITED, visits), (metrics_values.FINISHED, jobs), (metrics_values.SERIES, series), ("sql", 1)):
                    state[key] += more
                return {code}

            with (mock.patch.object(metrics_values, "traffic", traffic), mock.patch.object(metrics_values, "number", lambda _, name: float(state[name])),
                  mock.patch.object(metrics_values, "sql", lambda *_: state["sql"]), mock.patch.object(metrics_values.time, "sleep"),
                  mock.patch.object(metrics_values, "wait_until", lambda check, *_: check())):  # fmt: skip
                return {check.name.split()[0] for check in quietly(metrics_values.prove_traffic, None).failed}

        self.assertEqual(failed(), set())
        self.assertEqual(failed(visits=metrics_values.VISITS + 1), {"40"})
        self.assertEqual(failed(visits=metrics_values.VISITS - 1), {"40"})
        self.assertEqual(failed(jobs=0), {"finished"})
        self.assertEqual(failed(series=1), {"more"})
        self.assertEqual(failed(code=503), {"the"})

    def test_it_needs_the_shop_and_its_monitoring(self) -> None:
        with mock.patch.object(stack, "exists", return_value=False), self.assertRaises(Refused):
            proofs.prove_services(mock.Mock())


if __name__ == "__main__":
    unittest.main()
