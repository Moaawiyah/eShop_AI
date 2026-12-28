"""What the proof of the metrics Services puts into the cluster is removed again, however it ends (SHOP-089)."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from chart_checks import network, services
from gitops import admission
from monitoring import __main__ as commands
from monitoring import metrics_strangers as strangers
from monitoring import stack


class Cluster:
    """Keeps what is created until it is deleted; `stuck` stays whatever happens."""

    image_tag = "x"

    def __init__(self) -> None:
        self.found: set[tuple[str, str, str]] = set()
        self.stuck: set[str] = set()
        self.deleted: list[str] = []
        self.rules = ""

    def create(self, manifest: dict[str, Any]) -> None:
        self.found.add((manifest["metadata"].get("namespace", "default"), manifest["kind"].lower(), manifest["metadata"]["name"]))

    def kubectl(self, *args: str, check: bool = True, **_: Any) -> Any:
        out = ""
        if args[:2] == ("get", strangers.RULES):
            out = self.rules
        elif args[2] == "get":
            out = args[4] if (args[1], args[3], args[4]) in self.found else ""
        elif args[2] == "delete":
            for name in args[4:]:
                if (args[1], args[3], name) in self.found and name not in self.stuck:
                    self.found.remove((args[1], args[3], name))
                    self.deleted.append(name)
        return subprocess.CompletedProcess(args, 0, stdout=out, stderr="")

    def apply(self, _: Any, content: str = "") -> None:
        self.rules = json.dumps(content or admission.text())


class StrangerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.target: Any = Cluster()
        for patch in (mock.patch.object(strangers.time, "sleep"), mock.patch.object(admission, "apply", self.target.apply)):
            patch.start()
            self.addCleanup(patch.stop)

    def run_until(self, stop: Any) -> None:
        with strangers.strangers(self.target):
            self.assertEqual(len(self.target.found), 11)  # four pods, six policies, one namespace
            self.assertEqual(len(strangers.leftovers(self.target)), 12)
            stop()

    def test_the_ways_out_lead_to_the_three_ports_and_belong_to_no_real_pod(self) -> None:
        ways = strangers.ways()
        self.assertFalse(ways.keys() & network.approved().keys())
        self.assertTrue(all("proof-caller-to-" in name for name in ways))
        found = [admission.connection(spec) for spec in ways.values()]  # the rules of the API server can express each
        self.assertEqual({(way["peer"], way["port"]) for way in found if way["way"] == "Egress"},
                         {*((item.component, str(item.port)) for item in services.metrics().values()), ("proof-stranger", "8080")})  # fmt: skip
        self.assertEqual({way["pods"] for way in found if way["way"] == "Egress"}, {"proof-caller"})
        self.assertEqual([(way["pods"], way["peer"]) for way in found if way["way"] == "Ingress"], [("proof-stranger", "proof-caller")])

    def test_everything_is_removed_after_success_an_error_and_each_signal(self) -> None:
        def broken() -> None:
            raise ValueError

        handlers = [signal.getsignal(number) for number in strangers.STOPS]
        self.assertLessEqual({signal.SIGTERM, signal.SIGHUP, signal.SIGINT}, {*strangers.STOPS})
        self.run_until(lambda: None)
        with self.assertRaises(ValueError):
            self.run_until(broken)
        for number in strangers.STOPS:
            self.target.deleted.clear()
            with self.assertRaises(SystemExit) as end:
                self.run_until(lambda number=number: os.kill(os.getpid(), number))
            self.assertEqual(end.exception.code, 128 + number)
            self.assertEqual((self.target.found, strangers.leftovers(self.target)), (set(), []))
            self.assertEqual(self.target.deleted[0], "proof-talker")
            self.assertNotIn("proof-talker", self.target.deleted[1:6])  # the rule was first, its pod comes after all rules
        self.assertEqual([signal.getsignal(number) for number in strangers.STOPS], handlers)

    def test_a_second_signal_does_not_stop_the_removal(self) -> None:
        remove = strangers.remove

        def interrupted(target: Any) -> None:
            if target.found:
                os.kill(os.getpid(), signal.SIGTERM)
            remove(target)

        with mock.patch.object(strangers, "remove", interrupted):
            self.run_until(lambda: None)
        self.assertEqual(self.target.found, set())

    def test_what_cannot_be_removed_is_an_error_and_the_rest_is_removed(self) -> None:
        self.target.stuck = {"proof-outsider"}
        with self.assertRaisesRegex(RuntimeError, "left behind: pod proof-outsider. Remove it"):
            self.run_until(lambda: None)
        self.assertEqual(self.target.found, {(strangers.OUTSIDE, "pod", "proof-outsider")})

    def test_status_names_the_rest_of_a_killed_run_and_down_removes_it(self) -> None:
        self.target.create(strangers.TALKER)
        self.target.apply(None, admission.text(strangers.ways()))
        with mock.patch.object(stack, "problems", return_value=[]), mock.patch.object(stack, "describe", return_value=[]), \
                mock.patch.object(stack, "down") as down, mock.patch("builtins.print") as shown:  # fmt: skip
            self.assertEqual(commands.run(self.target, mock.Mock(command="status")), 1)
            text = str(shown.call_args_list)
            self.assertIn("networkpolicy proof-talker", text)
            self.assertIn("rules of the API server", text)
            self.assertEqual(commands.run(self.target, mock.Mock(command="down", yes=True)), 0)
            down.assert_called_once()
            self.assertEqual(commands.run(self.target, mock.Mock(command="status")), 0)

    def test_down_removes_the_monitoring_also_when_something_of_a_proof_stays(self) -> None:
        self.target.create(strangers.TALKER)
        self.target.stuck = {"proof-talker"}
        with mock.patch.object(stack, "down") as down, self.assertRaises(RuntimeError):
            commands.run(self.target, mock.Mock(command="down", yes=True))
        down.assert_called_once()


if __name__ == "__main__":
    unittest.main()
