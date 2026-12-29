"""`argocd verify` against a real API server: what Git says is no difference, whatever Kubernetes adds to it, and an addition inside
an object of the shop is one, although Argo CD doesn't see it (scripts/gitops/deployed.py, repair.py, SHOP-087). Nothing starts: no node."""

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
from chart_checks import render, services
from cluster_proofs.pods import pod
from gitops import applications, deployed, own, repair, source
from monitoring.metrics_strangers import PLACES, SHOP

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
    ("eshop-app", "service/backend-metrics", "/spec/sessionAffinity", "ClientIP"),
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
        application = applications.wanted(name, HERE) | {"status": {
            "sync": {"revision": HERE.commit}, "operationState": {"phase": "Succeeded", "syncResult": {"revision": HERE.commit}}}}  # fmt: skip
        kubectl_of = server.target.kubectl

        def without_rollout(*args: str, **options: Any) -> Any:  # no controller runs here
            return mock.Mock(stdout="") if "rollout" in args else kubectl_of(*args, **options)

        said = io.StringIO()
        with mock.patch.object(applications, "live", return_value=application), contextlib.redirect_stdout(said), mock.patch.object(
            type(server.target), "kubectl", side_effect=without_rollout), mock.patch.object(repair, "replace_stuck"):  # fmt: skip
            repair.restore(server.target, name, HERE)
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

    def test_the_monitoring_leaves_no_difference(self) -> None:
        """SHOP-089: its three Services come with the chart, and `monitoring up` adds only a Role and a RoleBinding here."""
        names = {"Service/backend-metrics", "Service/worker-metrics", "Service/watchdog-metrics"}
        self.assertLessEqual({name.removeprefix("Service/") for name in names}, services.APPROVED.keys())
        self.assertLessEqual(names, deployed.named(deployed.rendered("eshop-app", HERE)).keys())
        self.assertLessEqual(names, set(kubectl("get", "services", "-o", "jsonpath={range .items[*]}Service/{.metadata.name} {end}").split()))
        server.target.kubectl("create", "namespace", "monitoring")
        try:
            server.target.kubectl("apply", "--server-side", "-f", str(own.MONITORING))
            self.assertEqual(self.problems(), [])
        finally:
            server.target.kubectl("delete", "namespace", "monitoring", "--wait=false")

    def test_a_pod_that_a_killed_proof_left_behind_is_named(self) -> None:
        """`monitoring down` removes it (metrics_strangers.py)."""
        [name] = [name for name, space in PLACES.items() if space == SHOP]
        kubectl("create", "serviceaccount", "default")  # no controller makes it here
        try:
            server.target.create(pod(name, component=name, namespace=SHOP, image="x", command=["x"]))
            self.assertEqual(self.problems(), [f"Pod/{name} in eshop: does not belong to a workload in Git"])
        finally:
            kubectl("delete", "pod", name, "--ignore-not-found", "--grace-period=0", "--force")
            kubectl("delete", "serviceaccount", "default")
        self.assertEqual(self.problems(), [])

    def test_tracing_is_a_difference_until_it_is_off(self) -> None:
        def install(value: str) -> dict[str, Any]:
            chart = server.REPO / "deployment" / "helm" / "eshop-app"
            files = (part for file in ("values-image.yaml", "values-local.yaml") for part in ("--values", str(chart / file)))
            run = render.template(chart, *files, "--set", f"tracing.enabled={value}")
            self.assertEqual(run.returncode, 0, run.stderr)
            kubectl("apply", "-f", "-", stdin=run.stdout)
            return deployed.named(render.parse(run.stdout))

        on = install("true")
        try:
            found = " ".join(self.problems())
            self.assertIn("Deployment/backend in eshop: not as in Git", found)
            self.assertEqual(found.count("NetworkPolicy/"), 2, found)
        finally:
            off = install("false")
            kubectl("delete", *(name.lower() for name in on.keys() - off.keys()))  # Argo CD does this: prune
        self.assertEqual(self.problems(), [])

    def test_an_addition_that_the_api_server_does_not_compare_is_an_error(self) -> None:
        """The rules refuse the object of Git here, as after an update without `argocd admission`."""
        add("deployment/backend", f"{POD}/containers/0/env/-", {"name": "X", "value": "1"})
        real = deployed.rendered

        def invalid(name: str, at: source.Source) -> list[dict[str, Any]]:
            items = real(name, at)
            for item in items:
                if (item["kind"], item["metadata"]["name"]) == ("Deployment", "worker"):
                    item["spec"]["template"]["spec"]["containers"][0]["name"] = "Not Valid"
            return items

        try:
            with mock.patch.object(deployed, "rendered", side_effect=invalid), self.assertRaisesRegex(source.Refused, "Deployment/worker.*cannot be compared"):
                self.restore("eshop-app")
            self.assertEqual(self.problems(), [], "what can be compared was set back all the same")
        finally:
            self.restore("eshop-app")

    def test_more_objects_of_other_kinds(self) -> None:
        extra = {"configmap": ["--from-literal=a=b"], "serviceaccount": [], "ingress": ["--rule=h/=backend:8000"],
                 "poddisruptionbudget": ["--selector=a=b", "--min-available=1"], "resourcequota": ["--hard=pods=0"]}  # fmt: skip
        try:
            for kind, args in extra.items():
                kubectl("create", kind, "extra", *args)
            kubectl("create", "secret", "generic", "extra", "--from-literal=a=hunter2")
            kubectl("create", "secret", "generic", "backend-secrets", "--from-literal=a=hunter2")  # as `cluster.sh secrets`
            found = self.problems()
            self.assertEqual({line.split(" ")[0] for line in found}, {f"{kind}/extra" for kind in (*extra, "secret")}, found)
            self.assertNotIn("hunter2", str(found))
        finally:
            for kind in (*extra, "secret"):
                kubectl("delete", kind, "extra", "--ignore-not-found")
            kubectl("delete", "secret", "backend-secrets", "--ignore-not-found")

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
