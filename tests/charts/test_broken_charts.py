"""Every rule notices the mistake it exists for: the rendered charts are broken in one place at a time
(SHOP-086). Without this, a rule that never fires would look like a passing check. Needs Helm."""

from __future__ import annotations

import sys
import unittest
from collections.abc import Callable
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from chart_checks import network, probes, render, rules

Change = Callable[[Any], Any]


def put(**values: Any) -> Change:
    return lambda target: target.update(values)


def drop(key: str) -> Change:
    return lambda target: target.pop(key)


def setUpModule() -> None:
    render.require_complete(rules.missing_workloads(render.local("eshop-data") + render.local("eshop-app")))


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
            ("pod setting is not allowed", put(hostNetwork=True)),
            ("pod setting is not allowed", put(shareProcessNamespace=True)),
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

    def container(self, name: str) -> dict[str, Any]:
        return self.workload(name)["spec"]["template"]["spec"]["containers"][0]

    def test_probe_and_stop_mistakes(self) -> None:
        ready = {"httpGet": {"path": "/health/ready", "port": 8000}}
        alive = {"httpGet": {"path": "/health/live", "port": 8000}}
        needs_database = {"exec": {"command": ["python", "-m", "app.worker_health"]}}
        cases: list[tuple[str, str, Change]] = [
            *((name, f"{probe} is not", drop(probe)) for name in rules.USERS if name != "migrate"
              for probe in ("readinessProbe", "livenessProbe")),
            ("backend", "livenessProbe is not", put(livenessProbe=ready)),
            ("backend", "readinessProbe is not", put(readinessProbe=ready)),
            ("backend", "startupProbe is not", put(startupProbe=alive)),
            ("worker", "livenessProbe is not", put(livenessProbe=needs_database)),
            ("worker", "startupProbe is not", put(startupProbe=needs_database)),
            ("backend", "stops before", drop("lifecycle")),
            ("frontend", "stops before", drop("lifecycle")),
            *((name, "stops before", put(lifecycle={"preStop": hook})) for name in ("backend", "frontend")
              for hook in ({"sleep": {"seconds": 5}}, probes.run("sh", "-c", "sleep 6"),
                           probes.run("sh", "-c", "touch /tmp/draining && sleep 6; env"))),
        ]  # fmt: skip
        for name, expected, change in cases:
            with self.subTest(name=name, expected=expected):
                self.setUp()
                change(self.container(name))
                self.noticed(f"{name}: {expected}")

    def test_debug_mode(self) -> None:
        for name in ("backend", "worker"):
            self.setUp()
            self.setting(name, "APP_DEBUG")["value"] = "true"
            self.noticed(f"{name}: debug mode is on")

    def setting(self, workload: str, name: str) -> dict[str, Any]:
        return next(entry for entry in self.container(workload)["env"] if entry["name"] == name)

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
        self.named("redis-start", "ConfigMap")["data"]["AI_KEY_SALT"] = "x"
        self.noticed("secret in a ConfigMap (AI_KEY_SALT)")
        for name, change in (("backend", {"type": "NodePort"}), ("postgres", {"type": "LoadBalancer"}),
                             ("frontend", {"externalTrafficPolicy": "Cluster"})):  # fmt: skip
            self.setUp()
            self.named(name, "Service")["spec"].update(change)
            self.noticed(f"{name}: Service is open")

    def test_release_mistakes(self) -> None:
        mounts = lambda name: self.workload(name)["spec"]["template"]["spec"]["containers"][0]["volumeMounts"]  # noqa: E731
        claim = lambda name: next(v["persistentVolumeClaim"] for v in  # noqa: E731
                                  self.workload(name)["spec"]["template"]["spec"]["volumes"] if v["name"] == "media")  # fmt: skip
        cases: list[tuple[str, Callable[[], Any]]] = [
            ("backend: more or fewer", lambda: self.workload("backend")["spec"].update(replicas=2)),
            ("run twice", lambda: self.workload("worker")["spec"].update(strategy={"type": "RollingUpdate"})),
            ("backend: wrong access", lambda: mounts("backend")[1].pop("readOnly")),
            ("backend: uses another volume", lambda: claim("backend").update(claimName="data-postgres-0")),
            ("worker: uses another volume", lambda: claim("worker").update(claimName="media-2")),
            ("backend: uses another volume", lambda: claim("backend").update(readOnly=True)),
            *(("frontend: BACKEND_INTERNAL_URL is not", lambda url=url: self.setting("frontend", "BACKEND_INTERNAL_URL").update(
                value=url)) for url in ("http://backend:8001", "http://backend.other:8000", "https://backend:8000", "")),
            ("worker: wrong access", lambda: mounts("worker")[1].update(readOnly=True)),
            ("does not run before", lambda: self.workload("migrate")["metadata"].pop("annotations")),
            ("does not run before", lambda: self.workload("migrate")["metadata"]["annotations"].update(
                {"helm.sh/hook": "post-install,post-upgrade"})),
            ("does not end by itself", lambda: self.workload("migrate")["spec"].pop("activeDeadlineSeconds")),
            ("85 database connections", lambda: self.setting("backend", "DATABASE_POOL_SIZE").update(value="30")),
        ]  # fmt: skip
        for expected, change in cases:
            with self.subTest(expected=expected):
                self.setUp()
                change()
                self.noticed(expected)

    def test_a_missing_workload_is_named(self) -> None:
        """For example a lost migrate.yaml: a finding, not a crash of the check."""
        for name in rules.USERS:
            with self.subTest(name=name):
                self.setUp()
                missing = self.workload(name)
                self.data, self.app = ([d for d in chart if d is not missing] for chart in (self.data, self.app))
                self.noticed(f"{name}: the charts have no such workload")

    def test_every_single_network_policy_is_needed(self) -> None:
        documents = self.data + self.app
        policies = [d for d in documents if d["kind"] == "NetworkPolicy"]
        self.assertEqual(len(policies), 28)
        for policy in policies:
            rest = [d for d in documents if d is not policy]
            if policy["metadata"]["name"].endswith("-default-deny"):  # each chart brings one
                rest = [d for d in rest if not d["metadata"]["name"].endswith("-default-deny")]
            with self.subTest(policy=policy["metadata"]["name"]):
                self.assertNotEqual(network.differences(rest), [])

    def test_any_other_network_policy_is_noticed(self) -> None:
        """Exact comparison: it does not matter whether somebody thought of the address or port."""
        anywhere = {"ipBlock": {"cidr": "0.0.0.0/0"}}
        out = lambda s: s["egress"]  # noqa: E731
        cases: list[tuple[str, Change]] = [
            ("all-to-dns", lambda s: out(s).append({"ports": [{"port": 25, "protocol": "TCP"}]})),
            ("all-to-dns", lambda s: out(s).append({"to": [{"ipBlock": {"cidr": "169.254.169.254/32"}}]})),
            ("all-to-dns", lambda s: out(s).append({})),
            ("all-to-dns", lambda s: out(s)[0]["to"][0].pop("podSelector")),
            ("all-to-dns", lambda s: out(s)[0]["to"][0].pop("namespaceSelector")),
            ("all-to-dns", lambda s: out(s)[0].pop("ports")),
            ("worker-to-mailpit-out", lambda s: out(s)[0]["to"].append(anywhere)),
            ("worker-to-mailpit-out", lambda s: out(s)[0]["ports"][0].update(endPort=65535)),
            ("worker-to-mailpit-out", lambda s: out(s)[0]["ports"][0].update(protocol="UDP")),
            ("worker-to-mailpit-out", lambda s: out(s)[0]["ports"][0].pop("port")),
            ("prometheus-to-backend-in", lambda s: s["ingress"][0]["from"][0].pop("namespaceSelector")),
            ("prometheus-to-backend-in", lambda s: s["ingress"][0]["from"][0].pop("podSelector")),
            ("prometheus-to-worker-in", lambda s: s["ingress"][0]["ports"].append({"port": 8000, "protocol": "TCP"})),
            ("alertmanager-to-mailpit-in", lambda s: s["ingress"][0]["ports"][0].update(port=8025)),
            ("frontend-to-backend-in", lambda s: s["ingress"][0].pop("from")),
            ("frontend-to-backend-in", lambda s: s["ingress"][0]["from"].append(anywhere)),
            ("frontend-to-backend-in", lambda s: s["ingress"][0]["from"][0].update(namespaceSelector={})),
            ("frontend-to-backend-in", lambda s: s.update(podSelector={})),
            ("frontend-to-backend-in", lambda s: s["podSelector"].update(matchExpressions=[])),
            ("frontend-to-backend-in", lambda s: s.update(policyTypes=["Egress"])),
            ("outside-to-frontend-in", lambda s: s["ingress"][0]["from"][0]["ipBlock"].pop("except")),
            ("outside-to-frontend-in", lambda s: s["ingress"][0]["ports"].append({"port": 9229, "protocol": "TCP"})),
        ]
        for number, (name, change) in enumerate(cases):
            with self.subTest(name=name, number=number):
                self.setUp()
                change(self.named(name, "NetworkPolicy")["spec"])
                self.assertNotEqual(network.differences(self.data + self.app), [])

    def test_the_way_to_the_collector_is_open_only_with_tracing(self) -> None:
        documents = self.data + self.app
        self.assertEqual(len(network.differences(documents, tracing=True)), 2)
        traced = render.parse(render.template("eshop-app", *render.LOCAL["eshop-app"], "--set", "tracing.enabled=true").stdout)
        self.assertEqual(network.differences(self.data + traced, tracing=True), [])
        self.assertEqual(sorted(network.differences(self.data + traced)),
                         [f"{name}-to-otel-collector-out: not in ADR-0027" for name in ("backend", "worker")])  # fmt: skip

    def test_a_new_policy_or_one_for_another_namespace_is_noticed(self) -> None:
        extra = {"kind": "NetworkPolicy", "metadata": {"name": "x"}, "spec": {
            "podSelector": {}, "policyTypes": ["Egress"], "egress": [{"ports": [{"port": 25, "protocol": "TCP"}]}]}}
        self.assertNotEqual(network.differences([*self.data, *self.app, extra]), [])
        self.named("eshop-app-default-deny", "NetworkPolicy")["metadata"]["namespace"] = "elsewhere"
        self.assertNotEqual(network.differences(self.data + self.app), [])


if __name__ == "__main__":
    unittest.main()
