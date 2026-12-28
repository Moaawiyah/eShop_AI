"""`argocd verify` against a real API server: the installation itself is no difference, whatever Kubernetes adds to it, and
every change by hand is one (scripts/gitops/own.py, SHOP-087). Without a node, so nothing starts."""

from __future__ import annotations

import contextlib
import io
import json
import shutil
import sys
import unittest
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_admission as server
from gitops import applications, install, own, render, source, verify

MAIN = source.Source(source.REPOSITORY, "main", "c" * 40)
CONTROLLER, REDIS = "statefulset/argocd-application-controller", "deployment/argocd-redis"
POD = "/spec/template/spec"


def kubectl(*args: str, **options: Any) -> str:
    return str(server.target.kubectl(*args, **options).stdout)


def setUpModule() -> None:
    server.setUpModule()
    shutil.copy(install.upstream(render.CACHE), server.target.state)
    with contextlib.redirect_stdout(io.StringIO()) as said:
        own.install_exactly(server.target, MAIN)
    assert not said.getvalue(), f"a first installation has nothing to undo: {said.getvalue()}"
    applications.apply_projects(server.target, MAIN)
    kubectl("delete", "clusterrolebinding", "test")  # of the other tests: gives Argo CD all rights


class Verify(unittest.TestCase):
    def problems(self) -> list[str]:
        return own.problems(server.target, MAIN)

    def test_the_installation_is_no_difference(self) -> None:
        self.assertEqual(self.problems(), [])

    def test_the_monitoring_is_no_difference_and_its_rights_are_compared(self) -> None:
        kubectl("create", "namespace", "monitoring")
        kubectl("apply", "--server-side", "-f", str(own.MONITORING))
        try:
            self.assertEqual(self.problems(), [])
            more = json.dumps([{"op": "add", "path": "/rules/0/resources/-", "value": "secrets"}])
            kubectl("-n", "eshop", "patch", "role", "kube-state-metrics", "--type=json", "-p", more)
            self.assertEqual(self.problems(), ["Role/kube-state-metrics in eshop: missing or changed by hand"])
        finally:
            kubectl("-n", "eshop", "delete", "role,rolebinding", "kube-state-metrics")
            kubectl("delete", "namespace", "monitoring", "--wait=false")

    def test_changes_by_hand(self) -> None:
        def add(path: str, value: Any) -> str:
            return json.dumps([{"op": "add", "path": path, "value": value}])

        cases = (
            (CONTROLLER, add(f"{POD}/volumes/-", {"name": "node", "hostPath": {"path": "/"}})),
            # This API server refuses `privileged` itself; tests/argocd/test_own.py has that case.
            (CONTROLLER, add(f"{POD}/containers/0/securityContext", {"runAsUser": 0, "capabilities": {"add": ["SYS_ADMIN"]}})),
            (REDIS, add("/spec/template/metadata/labels/more", "x")),
            (REDIS, add(f"{POD}/hostPID", True)),
            (REDIS, add(f"{POD}/containers/0/readinessProbe", {"tcpSocket": {"port": 1}})),
            (REDIS, add("/spec/replicas", 2)),
            ("service/argocd-server", add("/spec/type", "NodePort")),
            ("service/argocd-redis", add("/spec/externalIPs", ["203.0.113.7"])),
            ("service/argocd-redis", add("/spec/publishNotReadyAddresses", True)),
            ("networkpolicy/default-deny", add("/spec/ingress", [{}])),
            ("configmap/argocd-cm", add("/data/more", "x")),
            ("secret/in-cluster", add("/data/namespaces", "")),
            ("role/argocd-server", add("/rules/-", {"apiGroups": ["*"], "resources": ["*"], "verbs": ["*"]})),
        )  # fmt: skip
        for name, change in cases:
            with self.subTest(name=name, change=change):
                before = json.loads(kubectl("-n", "argocd", "get", name, "-o", "json"))
                for key in ("resourceVersion", "uid"):
                    del before["metadata"][key]
                try:
                    kubectl("-n", "argocd", "patch", name, "--type=json", "-p", change)
                    found = self.problems()
                finally:
                    kubectl("replace", "-f", "-", stdin=json.dumps(before))
                self.assertEqual([text.lower() for text in found], [f"{name} in argocd: missing or changed by hand"])
        self.assertEqual(self.problems(), [])

    def test_installing_again_undoes_changes_by_hand(self) -> None:
        added = {"name": "node", "hostPath": {"path": "/"}}
        # `apply` alone would fail here: a volume with the directory of the node and the empty one of Git is invalid.
        empty = next(i for i, v in enumerate(json.loads(kubectl("-n", "argocd", "get", REDIS, "-o", "json"))["spec"]["template"]["spec"]["volumes"])
                     if "emptyDir" in v)  # fmt: skip
        directory = [{"op": "remove", "path": f"{POD}/volumes/{empty}/emptyDir"}, {"op": "add", "path": f"{POD}/volumes/{empty}/hostPath", "value": {"path": "/"}}]
        kubectl("-n", "argocd", "patch", REDIS, "--type=json", "-p", json.dumps(directory))
        for name, path, value in ((REDIS, f"{POD}/volumes/-", added), (REDIS, f"{POD}/hostPID", True), ("configmap/argocd-cm", "/data/more", "x"),
                                  ("service/argocd-server", "/spec/type", "NodePort"), ("networkpolicy/default-deny", "/spec/ingress", [{}])):  # fmt: skip
            kubectl("-n", "argocd", "patch", name, "--type=json", "-p", json.dumps([{"op": "add", "path": path, "value": value}]))
        applications.put(server.target, applications.wanted("eshop-app", MAIN))
        by_hand = {"spec": {"source": {"helm": {"parameters": [{"name": "environment", "value": "x"}]}}},
                   "metadata": {"finalizers": ["resources-finalizer.argocd.argoproj.io"]}}  # fmt: skip
        kubectl("-n", "argocd", "patch", "application", "eshop-app", "--type=merge", "-p", json.dumps(by_hand))
        kubectl("-n", "argocd", "patch", "appproject", "default", "--type=merge", "-p", '{"spec": {"clusterResourceWhitelist": [{"group": "*", "kind": "*"}]}}')
        self.assertEqual(len(self.problems()), 5)

        with contextlib.redirect_stdout(io.StringIO()):
            own.install_exactly(server.target, MAIN)
        applications.apply_projects(server.target, MAIN)
        applications.put(server.target, applications.wanted("eshop-app", MAIN))
        self.assertEqual(self.problems(), [])
        application = applications.live(server.target, "eshop-app")
        self.assertEqual(verify.definition_problems("eshop-app", application, MAIN), [])

    def test_foreign_objects(self) -> None:
        account = "--serviceaccount=argocd:argocd-application-controller"
        cases = (
            (("clusterrolebinding", "extra", "--clusterrole=cluster-admin", account), "ClusterRoleBinding/extra: gives Argo CD more rights"),
            (("rolebinding", "extra", "--clusterrole=view", account, "-n", "kube-system"), "RoleBinding/extra in kube-system: gives"),
            (("clusterrolebinding", "extra", "--clusterrole=view", "--group=system:serviceaccounts:argocd"), "ClusterRoleBinding/extra: gives"),
            (("rolebinding", "extra", "--clusterrole=view", account, "-n", "eshop"), "RoleBinding/extra in eshop: unknown to Git"),
            (("secret", "generic", "extra", "-n", "argocd"), "Secret/extra in argocd: unknown to Git"),
            (("cronjob", "extra", "--image=x", "--schedule=0 0 1 1 *", "-n", "argocd"), "CronJob/extra in argocd: does not belong"),
        )  # fmt: skip
        for args, expected in cases:
            with self.subTest(args=args):
                kubectl("create", *args)
                try:
                    found = self.problems()
                finally:
                    kubectl("delete", args[0], "extra", *(args[args.index("-n") :] if "-n" in args else ()))
                self.assertEqual((len(found), expected in found[0]), (1, True), found)


if __name__ == "__main__":
    unittest.main()
