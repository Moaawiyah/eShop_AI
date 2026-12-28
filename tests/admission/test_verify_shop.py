"""`argocd verify` against a real API server: what Git says is no difference, whatever Kubernetes adds to it, and an addition inside
an object of the shop is one, although Argo CD doesn't see it (scripts/gitops/deployed.py, SHOP-087). Nothing starts: no node."""

from __future__ import annotations

import contextlib
import io
import json
import sys
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_admission as server
from gitops import applications, deployed, source

HERE = source.resolve(local="HEAD")
POD = "/spec/template/spec"
STOLEN = {"name": "more", "image": "x", "envFrom": [{"secretRef": {"name": "postgres-secrets"}}], "securityContext": {
    "allowPrivilegeEscalation": False, "runAsNonRoot": True, "capabilities": {"drop": ["ALL"]}, "seccompProfile": {"type": "RuntimeDefault"}}}  # fmt: skip
ADDITIONS: tuple[tuple[str, str, str, Any], ...] = (
    ("eshop-app", "deployment/worker", f"{POD}/containers/-", STOLEN),
    ("eshop-app", "deployment/backend", f"{POD}/containers/0/env/-", {"name": "X", "value": "1"}),
    ("eshop-app", "deployment/frontend", "/spec/template/metadata/labels/more", "x"),
    ("eshop-app", "deployment/frontend", f"{POD}/terminationGracePeriodSeconds", 31),
    ("eshop-app", "service/backend", "/spec/sessionAffinity", "ClientIP"),
    ("eshop-app", "service/frontend", "/spec/sessionAffinity", "ClientIP"),
    ("eshop-data", "statefulset/postgres", f"{POD}/containers/0/env/-", {"name": "X", "value": "1"}),
    ("eshop-data", "configmap/redis-start", "/data/more", "x"),
)


def kubectl(*args: str, **options: Any) -> str:
    return str(server.target.kubectl("-n", "eshop", *args, **options).stdout)


def add(name: str, path: str, value: Any) -> None:
    kubectl("patch", name, "--type=json", "-p", json.dumps([{"op": "add", "path": path, "value": value}]))


def setUpModule() -> None:
    server.setUpModule()
    items = [item for name in applications.APPLICATIONS for item in deployed.rendered(name, HERE)]
    server.target.kubectl("-n", "eshop", "apply", "-f", "-", stdin=json.dumps({"apiVersion": "v1", "kind": "List", "items": items}))


class Shop(unittest.TestCase):
    def problems(self) -> list[str]:
        return deployed.problems(server.target, HERE)

    def restore(self, name: str) -> str:
        application = applications.wanted(name, HERE) | {"status": {"sync": {"revision": HERE.commit}}}
        kubectl_of = server.target.kubectl

        def without_rollout(*args: str, **options: Any) -> Any:  # no controller runs here
            return mock.Mock(stdout="") if "rollout" in args else kubectl_of(*args, **options)

        said = io.StringIO()
        with mock.patch.object(applications, "live", return_value=application), contextlib.redirect_stdout(said), mock.patch.object(
            type(server.target), "kubectl", side_effect=without_rollout):  # fmt: skip
            deployed.restore(server.target, name, HERE)
        return said.getvalue()

    def test_what_git_says_is_no_difference(self) -> None:
        self.assertEqual(self.problems(), [])
        kubectl("rollout", "restart", "deployment/worker")  # `secrets --rotate`
        self.assertEqual(self.problems(), [])

    def test_additions_are_noticed_and_removed(self) -> None:
        for application, name, path, value in ADDITIONS:
            with self.subTest(name=name, path=path):
                add(name, path, value)
                [found] = self.problems()
                self.assertTrue(found.lower().startswith(f"{name} in eshop: not as in git"), found)
                self.assertIn(f"argocd sync {application}", found)
                self.assertIn(name, self.restore(application).lower())
                self.assertEqual(self.problems(), [])

    def test_a_restored_service_keeps_its_address(self) -> None:
        before = json.loads(kubectl("get", "service", "backend", "-o", "json"))["spec"]
        add("service/backend", "/spec/sessionAffinity", "ClientIP")
        self.restore("eshop-app")
        self.assertEqual(json.loads(kubectl("get", "service", "backend", "-o", "json"))["spec"], before)

    def test_missing_and_foreign_objects(self) -> None:
        kubectl("create", "deployment", "extra", "--image=x")
        kubectl("create", "cronjob", "extra", "--image=x", "--schedule=0 0 1 1 *")
        try:
            self.assertEqual(self.problems(), ["Deployment/extra in eshop: unknown to Git", "CronJob/extra in eshop: does not belong to a workload in Git"])
        finally:
            kubectl("delete", "deployment/extra", "cronjob/extra")
        kept = json.loads(kubectl("get", "deployment", "worker", "-o", "json"))
        for key in ("resourceVersion", "uid"):
            del kept["metadata"][key]
        kubectl("delete", "deployment/worker")
        try:
            self.assertEqual(self.problems(), ["Deployment/worker in eshop: missing"])
        finally:
            kubectl("create", "-f", "-", stdin=json.dumps(kept))
        self.assertEqual(self.problems(), [])


if __name__ == "__main__":
    unittest.main()
