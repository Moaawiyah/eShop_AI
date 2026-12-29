"""`argocd sync` removes additions by hand: when, in which order, and when it must not (scripts/gitops/repair.py, SHOP-087)."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any
from unittest import mock

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parent)]
from gitops import __main__ as command
from gitops import applications, deployed, foreign, repair, source
from test_gitops import LOCAL, MAIN, Base, healthy

NAME = "eshop-app"
WORKER = {"kind": "Deployment", "metadata": {"name": "worker"}, "spec": {"containers": 1}}
MORE = WORKER | {"spec": {"containers": 2}}


class Repair(Base):
    def setUp(self) -> None:
        super().setUp()
        self.different: tuple[dict[str, Any], list[str]] = ({"Deployment/worker": (MORE, WORKER)}, [])
        compared = mock.patch.object(deployed, "compared", side_effect=lambda *_: self.compare())
        compared.start()
        self.addCleanup(compared.stop)
        self.during: Callable[[], None] = lambda: None

    def compare(self) -> tuple[dict[str, Any], list[str]]:
        self.target.calls.append("compared")
        self.during()
        return self.different

    @property
    def app(self) -> dict[str, Any]:
        return self.target.live[NAME]  # type: ignore[no-any-return]

    def patches(self) -> list[str]:
        return [call for call in self.target.calls if "patch deployment/worker" in call]

    def sync(self, at: source.Source = MAIN) -> None:
        with mock.patch.object(command, "resolve", return_value=at):
            command.run(self.target, argparse.Namespace(command="sync", application=NAME, revision=None, local=None))

    def test_the_command_removes_an_addition_before_it_waits_for_healthy_pods(self) -> None:
        """An added container without an image keeps the pods from ever getting healthy."""
        self.app["status"]["health"]["status"] = "Degraded"
        kubectl = self.target.kubectl

        def cured(*args: str, **options: Any) -> Any:
            if "deployment/worker" in args and "patch" in args:
                self.app["status"]["health"]["status"] = "Healthy"
            return kubectl(*args, **options)

        with mock.patch.object(self.target, "kubectl", side_effect=cured), mock.patch.object(applications, "GIVE_UP", -1):
            self.sync()
        calls = self.target.calls
        order = [next(i for i, call in enumerate(calls) if text in call) for text in ('"operation"', "compared", "patch deployment/worker", "rollout status")]
        self.assertEqual(order, sorted(order))
        self.assertEqual(len(self.patches()), 1)

    def test_another_source_is_refused_before_anything_changes(self) -> None:
        self.target.live[NAME] = healthy(NAME, LOCAL)
        with self.refused("follows TEST SOURCE.*Nothing was changed"):
            self.sync(MAIN)
        self.assertEqual([call for call in self.target.calls if not call.startswith("read")], [])

    def test_an_older_commit_on_this_computer_is_refused_before_the_sync(self) -> None:
        self.app["status"]["sync"]["revision"] = "e" * 40
        with self.refused("Nothing was changed"):
            self.sync()
        self.assertFalse([call for call in self.target.calls if '"operation"' in call])

    def test_a_running_or_failed_update_is_never_overtaken(self) -> None:
        """The new Deployments before the migration would be the worst case."""
        new = "e" * 40
        cases: dict[str, dict[str, Any]] = {
            "pending": {"operation": {"sync": {}}},
            "running": {"phase": "Running"}, "failed": {"phase": "Failed"}, "none": {"phase": ""},
            "the commit is compared, but an older one is deployed": {"syncResult": {"revision": new}},
            "a newer one is compared": {"sync": new},
        }  # fmt: skip
        for when in ("before", "after the comparison"):
            for name, case in cases.items():
                with self.subTest(name, when=when):
                    self.target.calls.clear()
                    self.target.live[NAME] = healthy(NAME)

                    def change(case: dict[str, Any] = case) -> None:
                        status = self.app["status"]
                        self.app.update({k: v for k, v in case.items() if k == "operation"})
                        status["operationState"].update({k: v for k, v in case.items() if k in ("phase", "syncResult")})
                        status["sync"]["revision"] = case.get("sync", MAIN.commit)

                    self.during = change if when != "before" else lambda: None
                    if when == "before":
                        change()
                    with self.refused("repeat"):
                        repair.restore(self.target, NAME, MAIN)
                    self.assertEqual(self.patches(), [])

    def test_what_cannot_be_compared_is_an_error(self) -> None:
        self.different = (self.different[0], ["Deployment/backend in eshop: cannot be compared with Git: refused"])
        with self.refused("Deployment/backend.*cannot be compared"):
            self.sync()
        self.assertEqual(len(self.patches()), 1)

    def stuck_database(self) -> None:
        """An addition in PostgreSQL's StatefulSet, whose pod never got ready with it."""
        database = {"kind": "StatefulSet", "metadata": {"name": "postgres"}, "spec": {"containers": 1}}
        self.different = ({"StatefulSet/postgres": (database | {"spec": {"containers": 2}}, database), **self.different[0]}, [])
        self.target.answers = {
            "get statefulset/postgres": json.dumps({"metadata": {"generation": 2}, "status": {"observedGeneration": 2, "updateRevision": "new"}}),
            "get pod/postgres-0": json.dumps({"metadata": {"labels": {"controller-revision-hash": "old"}},
                                              "status": {"conditions": [{"type": "Ready", "status": "False"}]}}),
        }  # fmt: skip

    def replaced(self) -> bool:
        """The pod was deleted, and only after the StatefulSet was set back."""
        found = [text for call in self.target.calls for text in ("patch statefulset/postgres", "delete pod/postgres-0") if text in call]
        self.assertEqual(found[:1], ["patch statefulset/postgres"])
        return found[1:] == ["delete pod/postgres-0"]

    def test_the_command_replaces_a_stuck_pod_before_it_waits(self) -> None:
        self.stuck_database()
        self.sync()
        self.assertTrue(self.replaced())
        calls = self.target.calls
        [deleted] = [i for i, call in enumerate(calls) if "delete pod/postgres-0" in call]
        self.assertLess(deleted, min(i for i, call in enumerate(calls) if "rollout status" in call))

    def test_a_stuck_pod_is_replaced_although_something_else_stops_the_command(self) -> None:
        """QA-087-R1: the next `sync` sees no difference in the StatefulSet any more, so it would never replace the pod."""
        self.stuck_database()
        self.different = (self.different[0], ["Deployment/backend in eshop: cannot be compared with Git: refused"])
        with self.refused("Deployment/backend.*cannot be compared"):
            self.sync()
        self.assertTrue(self.replaced())
        self.assertEqual(len(self.patches()), 1)

        self.target.calls.clear()
        self.stuck_database()
        original = repair.set_back

        def merged(*args: Any) -> None:  # right after the first object
            original(*args)
            self.app["status"]["sync"]["revision"] = "e" * 40

        with mock.patch.object(repair, "set_back", side_effect=merged), self.refused("repeat"):
            self.sync()
        self.assertTrue(self.replaced())
        self.assertEqual(self.patches(), [])

    def test_a_failed_sync_changes_nothing(self) -> None:
        self.app["status"]["operationState"] |= {"phase": "Failed", "message": "job migrate failed"}
        with self.refused("failed and is not repeated: job migrate failed"):
            self.sync()
        self.assertEqual(self.patches(), [])

    def test_a_broken_pod_of_a_statefulset_is_replaced(self) -> None:
        """Kubernetes waits until it is ready before it takes the new definition, so forever."""
        for ready, version, deleted in (("False", "old", True), ("True", "old", False), ("False", "new", False)):
            with self.subTest(ready=ready, version=version):
                self.target.calls.clear()
                self.target.answers = {
                    "get statefulset/postgres": json.dumps({"metadata": {"generation": 2}, "status": {"observedGeneration": 2, "updateRevision": "new"}}),
                    "get pod/postgres-0": json.dumps({"metadata": {"labels": {"controller-revision-hash": version}},
                                                      "status": {"conditions": [{"type": "Ready", "status": ready}]}}),
                }  # fmt: skip
                repair.replace_stuck(self.target, "postgres")
                self.assertEqual(any("delete pod/postgres-0" in call for call in self.target.calls), deleted)


class DebugContainers(Base):
    def test_a_debug_container_in_a_running_pod_is_reported(self) -> None:
        item: dict[str, Any] = {"kind": "Pod", "metadata": {"name": "b", "ownerReferences": [{"kind": "Job", "name": "migrate", "controller": True}]}, "spec": {}}
        answer = mock.Mock(side_effect=lambda *_, **__: subprocess.CompletedProcess((), 0, json.dumps({"items": [item]}), ""))
        with mock.patch.object(self.target, "kubectl", answer):
            self.assertEqual(foreign.pod_problems(self.target, {"Job/migrate"}, "eshop"), [])
            item["spec"]["ephemeralContainers"] = [{"name": "debug"}]
            self.assertEqual(foreign.pod_problems(self.target, {"Job/migrate"}, "eshop"), ["Pod/b in eshop: somebody added a debug container; delete the pod"])
