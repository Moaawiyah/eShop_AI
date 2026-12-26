"""Every rule notices the mistake it exists for: the rendered charts are broken in one place at a time
(SHOP-086). Without this, a rule that never fires would look like a passing check. Needs Helm."""

from __future__ import annotations

import sys
import unittest
from collections.abc import Callable
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from chart_checks import network, render, rules

Change = Callable[[Any], Any]


def put(**values: Any) -> Change:
    return lambda target: target.update(values)


def drop(key: str) -> Change:
    return lambda target: target.pop(key)


class BrokenCharts(unittest.TestCase):
    def setUp(self) -> None:
        self.data, self.app = render.local("eshop-data"), render.local("eshop-app")

    def workload(self, name: str) -> dict[str, Any]:
        return rules.workloads(self.data + self.app)[name]

    def named(self, name: str, kind: str) -> dict[str, Any]:
        return next(d for d in self.data + self.app if d["metadata"]["name"] == name and d["kind"] == kind)

    def noticed(self, expected: str) -> None:
        found = rules.problems(self.data, self.app)
        self.assertTrue([text for text in found if expected in text], f"'{expected}' not noticed; found: {found}")

    def test_pod_mistakes(self) -> None:
        cases: list[tuple[str, Change]] = [
            ("service links are on", put(enableServiceLinks=True)),
            ("service links are on", drop("enableServiceLinks")),
            ("Kubernetes token", drop("automountServiceAccountToken")),
            ("Kubernetes token", put(serviceAccountName="admin")),
            ("numeric user", lambda pod: pod["securityContext"].update(runAsUser=0)),
            ("numeric user", lambda pod: pod["securityContext"].pop("runAsUser")),
            ("may run as root", lambda pod: pod["securityContext"].update(runAsNonRoot=False)),
            ("may run as root", lambda pod: pod["securityContext"].update(runAsGroup=0)),
            ("seccomp", lambda pod: pod["securityContext"].pop("seccompProfile")),
            ("namespace of the host", put(hostNetwork=True)),
            ("volume type", lambda pod: pod["volumes"].append({"name": "x", "hostPath": {"path": "/"}})),
            ("volume type", lambda pod: pod["volumes"].append({"name": "x", "secret": {"secretName": "x"}})),
            ("size limit", lambda pod: pod["volumes"].append({"name": "x", "emptyDir": {}})),
            ("locked down", lambda pod: pod.update(initContainers=[{"image": "x"}])),
        ]
        for name in rules.USERS:
            for expected, change in cases:
                with self.subTest(name=name, expected=expected):
                    self.setUp()
                    change(self.workload(name)["spec"]["template"]["spec"])
                    self.noticed(f"{name}: ")
                    self.noticed(expected)

    def test_container_mistakes(self) -> None:
        cases: list[tuple[str, Change]] = [
            ("locked down", lambda c: c["securityContext"].update(privileged=True)),
            ("locked down", lambda c: c["securityContext"].update(allowPrivilegeEscalation=True)),
            ("locked down", lambda c: c["securityContext"].update(readOnlyRootFilesystem=False)),
            ("locked down", lambda c: c["securityContext"].update(runAsUser=0)),
            ("locked down", lambda c: c["securityContext"]["capabilities"].update(add=["NET_ADMIN"])),
            ("not pinned", lambda c: c.update(image=c["image"].split(":")[0] + ":latest")),
            ("not pinned", lambda c: c.update(image=c["image"].split(":")[0])),
            ("could be pulled", put(imagePullPolicy="Always")),
            ("could be pulled", drop("imagePullPolicy")),
            ("limits are missing", lambda c: c["resources"].pop("limits")),
            ("limits are missing", lambda c: c["resources"]["limits"].pop("memory")),
            ("limits are missing", lambda c: c["resources"]["requests"].pop("cpu")),
            ("port of the host", put(ports=[{"containerPort": 1, "hostPort": 1}])),
            ("other Secrets", lambda c: c.setdefault("envFrom", []).append({"secretRef": {"name": "other"}})),
            ("single keys", lambda c: c.setdefault("env", []).append({"name": "A", "valueFrom": {"secretKeyRef": {}}})),
            ("written into", lambda c: c.setdefault("env", []).append({"name": "REDIS_PASSWORD", "value": "x"})),
            ("written into", lambda c: c.setdefault("env", []).append({"name": "DB", "value": "postgres://a:b@c/d"})),
        ]
        for name in rules.USERS:
            for expected, change in cases:
                with self.subTest(name=name, expected=expected):
                    self.setUp()
                    change(self.workload(name)["spec"]["template"]["spec"]["containers"][0])
                    self.noticed(f"{name}: ")
                    self.noticed(expected)
        for probe in ("readinessProbe", "livenessProbe"):
            self.setUp()
            self.workload("backend")["spec"]["template"]["spec"]["containers"][0].pop(probe)
            self.noticed("backend: probe is missing")

    def test_only_the_migration_may_hold_the_migration_role(self) -> None:
        for name in ("backend", "worker", "frontend", "mailpit"):
            self.setUp()
            sources = self.workload(name)["spec"]["template"]["spec"]["containers"][0].setdefault("envFrom", [])
            sources.append({"secretRef": {"name": "migrate-secrets"}})
            self.noticed(f"{name}: holds other Secrets")

    def test_object_mistakes(self) -> None:
        self.app.append({"kind": "Secret", "metadata": {"name": "x"}})
        self.noticed("kind Secret")
        self.app[-1]["kind"] = "ClusterRoleBinding"
        self.noticed("kind ClusterRoleBinding")
        self.setUp()
        self.named("app-config", "ConfigMap")["data"]["AI_KEY_SALT"] = "x"
        self.noticed("secret in a ConfigMap (AI_KEY_SALT)")
        for name, change in (("backend", {"type": "NodePort"}), ("postgres", {"type": "LoadBalancer"}),
                             ("frontend", {"externalTrafficPolicy": "Cluster"})):  # fmt: skip
            self.setUp()
            self.named(name, "Service")["spec"].update(change)
            self.noticed(f"{name}: Service is open")

    def test_release_mistakes(self) -> None:
        mounts = lambda name: self.workload(name)["spec"]["template"]["spec"]["containers"][0]["volumeMounts"]  # noqa: E731
        cases: list[tuple[str, Callable[[], Any]]] = [
            ("backend: more or fewer", lambda: self.workload("backend")["spec"].update(replicas=2)),
            ("run twice", lambda: self.workload("worker")["spec"].update(strategy={"type": "RollingUpdate"})),
            ("backend: wrong access", lambda: mounts("backend")[1].pop("readOnly")),
            ("worker: wrong access", lambda: mounts("worker")[1].update(readOnly=True)),
            ("does not run before", lambda: self.workload("migrate")["metadata"].pop("annotations")),
            ("does not run before", lambda: self.workload("migrate")["metadata"]["annotations"].update(
                {"helm.sh/hook": "post-install,post-upgrade"})),
            ("91 database connections", lambda: self.named("app-config", "ConfigMap")["data"].update(
                DATABASE_POOL_SIZE="25")),
        ]  # fmt: skip
        for expected, change in cases:
            with self.subTest(expected=expected):
                self.setUp()
                change()
                self.noticed(expected)

    def test_every_single_network_policy_is_needed(self) -> None:
        documents = self.data + self.app
        policies = [d for d in documents if d["kind"] == "NetworkPolicy"]
        self.assertEqual(len(policies), 18)
        for policy in policies:
            rest = [d for d in documents if d is not policy]
            if policy["metadata"]["name"].endswith("-default-deny"):  # each chart brings one
                rest = [d for d in rest if not d["metadata"]["name"].endswith("-default-deny")]
            with self.subTest(policy=policy["metadata"]["name"]):
                self.assertNotEqual(network.differences(rest), [])

    def test_wider_network_policies_are_noticed(self) -> None:
        cases: list[tuple[str, str, Change]] = [
            ("frontend-to-backend-in", "stranger to backend:8000", lambda s: s["ingress"][0].pop("from")),
            ("frontend-to-backend-in", "outside to backend:8000",
             lambda s: s["ingress"][0]["from"].append({"ipBlock": {"cidr": "0.0.0.0/0"}})),
            ("frontend-to-backend-in", "false frontend to backend:8000",
             lambda s: s["ingress"][0]["from"][0].update(namespaceSelector={})),
            ("outside-to-frontend-in", "stranger to frontend:3000",
             lambda s: s["ingress"][0]["from"][0]["ipBlock"].pop("except")),
            ("all-to-dns", "worker to outside:443", lambda s: s["egress"].append({})),
        ]
        for name, expected, change in cases:
            with self.subTest(name=name, expected=expected):
                self.setUp()
                if expected.startswith("stranger"):  # its own way out must be open to see the way in
                    self.app.append({"kind": "NetworkPolicy", "metadata": {"name": "x"}, "spec": {
                        "podSelector": {"matchLabels": {rules.COMPONENT: "stranger"}},
                        "policyTypes": ["Egress"], "egress": [{}]}})  # fmt: skip
                change(self.named(name, "NetworkPolicy")["spec"])
                found = network.differences(self.data + self.app)
                self.assertIn(f"open but not in ADR-0027: {expected}", found)


if __name__ == "__main__":
    unittest.main()
