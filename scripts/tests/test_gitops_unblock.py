"""`argocd unblock` ends a sync only when no migration can be running (SHOP-087)."""

from __future__ import annotations

import copy
import json
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parent)]
from cluster_proofs.lock import images_unchanged
from gitops import unblock
from test_gitops import MAIN, Base, healthy

IMAGE = f"eshop-local/backend:{'b' * 12}"
WAITING = {"state": {"waiting": {"reason": "ErrImageNeverPull"}}, "lastState": {}, "restartCount": 0, "containerID": ""}
OLDER = "e" * 40


class Unblock(Base):
    def setUp(self) -> None:
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.target.state = Path(folder.name)
        self.images = ["docker.io/eshop-local/backend:" + "a" * 12]
        self.target.pods["migrate"] = [{"spec": {"containers": [{"image": IMAGE}]}, "status": {"containerStatuses": [copy.deepcopy(WAITING)]}}]
        self.target.node_exec = lambda *args: json.dumps({"images": [{"repoTags": self.images}, {"repoTags": None}]})
        self.after = healthy("eshop-app")
        blocked = healthy("eshop-app")
        blocked["operation"] = {}
        blocked["status"]["operationState"] = {"phase": "Running", "startedAt": "2026-12-28T08:00:00Z", "syncResult": {"revision": OLDER}}
        self.target.live["eshop-app"] = blocked
        ask = self.target.kubectl

        def kubectl(*args: str, **options: Any) -> Any:
            if "--type=json" in args:
                self.patches.append(json.loads(args[-1]))
                self.target.live["eshop-app"] = self.after
            return ask(*args, **options)

        self.patches: list[list[dict[str, str]]] = []
        self.target.kubectl = kubectl

    @property
    def container(self) -> dict[str, Any]:
        found: dict[str, Any] = self.target.pods["migrate"][0]["status"]["containerStatuses"][0]
        return found

    def nothing_stopped(self, text: str) -> None:
        with self.refused(text):
            unblock.unblock(self.target)
        self.assertEqual(self.patches, [])

    def test_a_revert_is_deployed_after_the_waiting_sync_was_ended(self) -> None:
        unblock.unblock(self.target)
        (patch,) = self.patches
        self.assertEqual(patch[-1], {"op": "replace", "path": "/status/operationState/phase", "value": "Terminating"})
        self.assertEqual([step["value"] for step in patch if step["op"] == "test"], ["Running", "2026-12-28T08:00:00Z"])  # exactly that sync
        self.assertIn(f"eshop-app: Synced, Healthy, commit {MAIN.commit[:12]}", self.output.getvalue())

    def test_without_a_revert_it_says_what_is_missing(self) -> None:
        self.after["status"]["sync"]["revision"] = OLDER
        with mock.patch.object(unblock, "wait_for") as wait:
            unblock.unblock(self.target)
        wait.assert_not_called()
        self.assertIn("merge the revert", self.output.getvalue())

    def test_a_migration_that_started_is_never_stopped(self) -> None:
        for change in (
            {"state": {"running": {}}}, {"state": {"terminated": {"exitCode": 1}}}, {"state": {}},
            {"state": {"waiting": {"reason": "ContainerCreating"}}}, {"state": {"waiting": {"reason": "CrashLoopBackOff"}}},
            {"lastState": {"terminated": {}}}, {"restartCount": 1}, {"containerID": "containerd://x"},
        ):  # fmt: skip
            with self.subTest(change=change):
                self.setUp()
                self.container.update(change)
                self.nothing_stopped("it may be running")

    def test_any_other_pod_of_the_migration_refuses(self) -> None:
        running = copy.deepcopy(self.target.pods["migrate"][0])
        running["status"]["containerStatuses"][0]["state"] = {"running": {}}
        for pods in ([], [*self.target.pods["migrate"], running], [{"spec": {"containers": []}, "status": {}}]):
            with self.subTest(pods=len(pods)):
                self.target.pods["migrate"] = pods
                self.nothing_stopped("it may be running")

    def test_an_image_that_has_arrived_starts_by_itself(self) -> None:
        self.images.append(f"docker.io/{IMAGE}")
        self.nothing_stopped("starts by itself")

    def load(self, start: threading.Event, seconds: float) -> threading.Thread:
        """`cluster.sh images` puts the missing image into the node."""

        def run() -> None:
            with images_unchanged(self.target.state):
                start.set()
                time.sleep(seconds)
                self.images.append(f"docker.io/{IMAGE}")

        thread = threading.Thread(target=run)
        thread.start()
        self.addCleanup(thread.join)
        return thread

    def test_an_image_that_is_just_being_loaded_is_waited_for(self) -> None:
        start = threading.Event()
        self.load(start, 0.5)
        start.wait(5)
        self.nothing_stopped("starts by itself")

    def test_no_image_arrives_between_the_check_and_the_end(self) -> None:
        inside, threads = [], []

        def wait(*_: object) -> bool:
            threads.append(self.load(threading.Event(), 0))
            time.sleep(0.3)
            inside.append(list(self.images))
            return True

        with mock.patch.object(unblock, "wait_until", side_effect=wait):
            unblock.unblock(self.target)
        threads[0].join(5)
        self.assertEqual((f"docker.io/{IMAGE}" in inside[0], f"docker.io/{IMAGE}" in self.images), (False, True))

    def test_a_node_that_does_not_answer_is_no_missing_image(self) -> None:
        self.target.node_exec = mock.Mock(side_effect=subprocess.CalledProcessError(1, "docker"))
        with self.assertRaises(subprocess.CalledProcessError):
            unblock.unblock(self.target)
        self.assertEqual(self.patches, [])

    def test_nothing_to_end(self) -> None:
        for phase, operation in (("Succeeded", True), ("Terminating", True), ("Running", False)):
            with self.subTest(phase=phase):
                self.setUp()
                live = self.target.live["eshop-app"]
                live["status"]["operationState"]["phase"] = phase
                if not operation:
                    del live["operation"]
                self.nothing_stopped("no sync of eshop-app is running")

    def test_argo_cd_does_not_answer(self) -> None:
        self.after["operation"] = {}
        with mock.patch.object(unblock, "wait_until", return_value=False), self.refused("did not end the sync"):
            unblock.unblock(self.target)


if __name__ == "__main__":
    unittest.main()
