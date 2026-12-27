"""What the cluster proofs may touch, and what they leave behind (SHOP-086). No cluster: a fake answers.

That the outages really happen is proven by `scripts/cluster.sh proofs --outages`.
"""

from __future__ import annotations

import re
import subprocess
import sys
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cluster_proofs import deploy, outages, rotation, visitors
from cluster_proofs.core import Report

PROOF_POD = "a" * 64
REDIRECT = "PREROUTING -d 169.254.169.254/32 -p tcp -m tcp --dport 80 -j DNAT --to-destination 172.18.0.9:80"


def item(kind: str, name: str, **status: Any) -> dict[str, Any]:
    return {"kind": kind, "metadata": {"name": name}, "status": status}


class FakeTarget:
    """A node with two databases: the processes 11 and 12 belong to the proof, 21 and 22 to the real shop."""

    node, origin, image_tag = "node", "http://127.0.0.1:1", "0" * 12

    def __init__(self) -> None:
        self.container = f"containerd://{PROOF_POD}"
        self.shop: list[dict[str, Any]] = []
        self.service = ""
        self.commands: list[tuple[str, ...]] = []
        self.rules = ["-P PREROUTING ACCEPT", "-A PREROUTING -j KUBE-SERVICES", f"-A {REDIRECT}"]
        self.broken = ""

    def get(self, *args: str, namespace: str = "eshop-proofs") -> dict[str, Any]:
        if namespace == "eshop":
            return {"items": self.shop}
        return {"items": [item("Pod", "postgres-0", containerStatuses=[{"containerID": self.container}])]}

    def kubectl(self, *args: str, **_: Any) -> Any:
        return subprocess.CompletedProcess(args, 0, stdout=self.service, stderr="")

    def node_exec(self, *args: str) -> str:
        self.commands.append(args)
        if self.broken and self.broken in args:
            raise subprocess.CalledProcessError(1, args)
        if args[0] == "pgrep":
            return "11\n12\n21\n22\n"
        if "grep" in " ".join(args):
            owners = {"11": PROOF_POD, "12": PROOF_POD, "13": PROOF_POD, "21": "b" * 64, "22": "b" * 64}
            return "".join(f"/proc/{number}/cgroup\n" for number, owner in owners.items() if args[-1] in owner)
        return "\n".join(self.rules) if "-S" in args else ""


class SignalTests(unittest.TestCase):
    def test_only_the_processes_of_the_proof_pod_are_paused(self) -> None:
        target = FakeTarget()
        found = outages.processes(target, "postgres", "-x", "postgres")  # type: ignore[arg-type]
        self.assertEqual(found, ["11", "12"])
        outages.signal(target, "STOP", found)  # type: ignore[arg-type]
        self.assertEqual(target.commands[-1][-3:], ("-STOP", "11", "12"))

    def test_without_a_running_container_nothing_is_signalled(self) -> None:
        for container in ("", "containerd://", "containerd://" + "c" * 64):
            target = FakeTarget()
            target.container = container
            with self.subTest(container=container), self.assertRaises(RuntimeError):
                outages.processes(target, "postgres", "-x", "postgres")  # type: ignore[arg-type]

    def test_the_database_continues_after_a_failure(self) -> None:
        target = FakeTarget()
        with (
            mock.patch.object(outages, "restarts", return_value=("p", 0)),
            mock.patch.object(outages, "watch", side_effect=OSError),
        ):
            self.assertRaises(OSError, outages.prove_silent, target, Report(), None)
        self.assertEqual([c[-3:] for c in target.commands[-2:]], [("-STOP", "11", "12"), ("-CONT", "11", "12")])


class RealShopTests(unittest.TestCase):
    def test_any_workload_of_the_shop_stops_the_proofs(self) -> None:
        for found in (item("StatefulSet", "postgres"), item("Deployment", "mailpit"), item("Pod", "x", phase="Running"),
                      item("Job", "migrate"), item("Job", "migrate", conditions=[{"type": "Complete", "status": "False"}])):  # fmt: skip
            target = FakeTarget()
            target.shop = [found]
            with self.subTest(found=found), self.assertRaisesRegex(SystemExit, "in use.*Before the proofs"):
                deploy.install(target, Report())  # type: ignore[arg-type]
            self.assertEqual(target.commands, [])
        target = FakeTarget()
        target.service = "service/frontend\n"
        self.assertRaises(SystemExit, deploy.require_no_shop, target)

    def test_a_finished_migration_does_not(self) -> None:
        target = FakeTarget()
        target.shop = [
            item("Job", "migrate", conditions=[{"type": "Complete", "status": "True"}]),
            item("Pod", "migrate-x", phase="Succeeded"),
        ]
        deploy.require_no_shop(target)  # type: ignore[arg-type]

    def test_the_guide_has_the_section_that_the_refusal_names(self) -> None:
        guide = (deploy.REPO / "docs" / "DEVELOPMENT.md").read_text(encoding="utf-8")
        self.assertIn("**Before the proofs:**", guide)


class VisitorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.docker: list[str] = []
        self.fail_at = ""
        for name in ("run", "docker"):
            where = visitors.subprocess if name == "run" else visitors
            patch = mock.patch.object(where, name, side_effect=self.answer)
            patch.start()
            self.addCleanup(patch.stop)

    def answer(self, *args: Any, **_: Any) -> str:
        text = " ".join(args[0] if isinstance(args[0], list) else args)
        self.docker.append(text)
        if self.fail_at and self.fail_at in text:
            raise RuntimeError(text)
        return "172.18.0.9"

    def removed_last(self) -> bool:
        return self.docker[-1] == "docker rm --force node-visitor-a node-visitor-b"

    def test_an_old_redirect_goes_before_the_new_one_comes(self) -> None:
        target = FakeTarget()
        with visitors.Visitors(target):  # type: ignore[arg-type]
            rules = [c[3:] for c in target.commands if "-D" in c or "-I" in c]
            self.assertEqual(rules[0], ("-D", *REDIRECT.split()))
            self.assertEqual([r[0] for r in rules], ["-D", "-I"])
        self.assertTrue(self.removed_last())

    def test_a_failed_start_leaves_nothing(self) -> None:
        for step in ("node-visitor-b --network", "inspect"):
            self.fail_at, target = step, FakeTarget()
            with self.subTest(step=step), self.assertRaises(RuntimeError):
                visitors.Visitors(target).__enter__()  # type: ignore[arg-type]
            self.assertTrue(self.removed_last())

    def test_the_containers_go_even_when_the_node_is_gone(self) -> None:
        target = FakeTarget()
        with self.assertRaises(subprocess.CalledProcessError), visitors.Visitors(target):  # type: ignore[arg-type]
            target.broken = "iptables"
        self.assertTrue(self.removed_last())


class LeakSearchTests(unittest.TestCase):
    def test_the_password_of_every_customer_is_searched_for(self) -> None:
        report = Report()
        with mock.patch.object(rotation, "Browser"):
            people = [rotation.Customer(FakeTarget(), report) for _ in range(2)]  # type: ignore[arg-type]
        self.assertEqual(report.private, {person.password for person in people})
        self.assertTrue(all(re.fullmatch(r"proof [0-9a-f]{32} pass", password) for password in report.private))


if __name__ == "__main__":
    unittest.main()
