"""What the proof of the metrics Services puts into the cluster is removed again, however it ends (SHOP-089)."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from chart_checks import services
from cluster_proofs import network as cluster_network
from cluster_proofs.pods import talker_policy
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

    def create(self, manifest: dict[str, Any]) -> None:
        self.found.add((manifest["metadata"].get("namespace", "default"), manifest["kind"].lower(), manifest["metadata"]["name"]))

    def kubectl(self, *args: str, check: bool = True, **_: Any) -> Any:
        out = ""
        if args[2] == "get":
            out = args[4] if (args[1], args[3], args[4]) in self.found else ""
        elif args[2] == "delete":
            for name in args[4:]:
                if (args[1], args[3], name) in self.found and name not in self.stuck:
                    self.found.remove((args[1], args[3], name))
                    self.deleted.append(name)
        return subprocess.CompletedProcess(args, 0, stdout=out, stderr="")


class StrangerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.target: Any = Cluster()
        patch = mock.patch.object(strangers.time, "sleep")
        patch.start()
        self.addCleanup(patch.stop)

    def run_until(self, stop: Any) -> None:
        with strangers.strangers(self.target):
            self.assertEqual(len(self.target.found), 5)  # three pods, one policy, one namespace
            self.assertEqual(len(strangers.leftovers(self.target)), 5)
            stop()

    def test_the_shop_gets_a_pod_and_no_rule(self) -> None:
        """The restrictions stay while they are tried: nothing touches the network rules in `eshop` or the rules of the API server."""
        with mock.patch.object(admission, "apply") as rules:
            self.run_until(lambda: self.assertEqual({(kind, name) for space, kind, name in self.target.found if space == "eshop"}, {("pod", "proof-stranger")}))
        rules.assert_not_called()

    def test_a_pod_of_the_same_namespace_is_tried_in_the_throwaway_copy(self) -> None:
        """There `talker` may leave, so only the receivers can refuse it."""
        target = mock.Mock(get=lambda *_, **__: {"status": {"podIP": "10.244.0.9"}, "items": [{"status": {"podIP": "10.244.0.9"}}]})
        tried = {p.target: p.allowed for p in cluster_network.paths(target, "192.0.2.1") if p.source == "talker" and p.namespace == cluster_network.NAMESPACE}
        for name in services.metrics():
            self.assertIs(tried[name], False)
        self.assertEqual(talker_policy()["spec"]["egress"], [{}])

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
        self.target.create({"kind": "Pod", "metadata": {"name": "proof-stranger", "namespace": "eshop"}})
        with mock.patch.object(stack, "problems", return_value=[]), mock.patch.object(stack, "describe", return_value=[]), \
                mock.patch.object(stack, "down") as down, mock.patch("builtins.print") as shown:  # fmt: skip
            self.assertEqual(commands.run(self.target, mock.Mock(command="status")), 1)
            text = str(shown.call_args_list)
            self.assertIn("networkpolicy proof-talker", text)
            self.assertIn("pod proof-stranger", text)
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
