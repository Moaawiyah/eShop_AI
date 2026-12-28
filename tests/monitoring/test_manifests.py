"""The manifests of the monitoring keep the rules, and every rule notices the mistake it exists for (SHOP-089)."""

from __future__ import annotations

import unittest
from collections.abc import Callable
from typing import Any

import support  # noqa: F401
from chart_checks import network as charts
from monitoring import manifests, network, rules

Change = Callable[[Any], Any]
ORIGIN = r"--web.cors.origin=http://127\.0\.0\.1:9090"


def put(**values: Any) -> Change:
    return lambda target: target.update(values)


def pod(change: Change) -> Change:
    return lambda deployment: change(deployment["spec"]["template"]["spec"])


def container(change: Change) -> Change:
    return pod(lambda spec: change(spec["containers"][0]))


class ManifestTests(unittest.TestCase):
    def expect(self, kind: str, name: str, cases: list[tuple[str, Change]], *, tracing: bool = False) -> None:
        for number, (expected, change) in enumerate(cases):
            with self.subTest(name=name, expected=expected, number=number):
                documents = manifests.documents(tracing=tracing)
                change(next(d for d in documents if (d["kind"], d["metadata"]["name"]) == (kind, name)))
                found = rules.problems(documents, tracing=tracing)
                self.assertTrue([text for text in found if expected in text], f"'{expected}' not noticed; found: {found}")

    def test_both_folders_keep_the_rules(self) -> None:
        self.assertEqual(rules.problems(manifests.documents()), [])
        self.assertEqual(rules.problems(manifests.documents(tracing=True), tracing=True), [])

    def test_the_plan_for_the_memory(self) -> None:
        self.assertLessEqual(sum(limit for *_, limit in rules.WORKLOADS.values()), 832)
        self.assertLessEqual(sum(limit for *_, limit in rules.TRACING.values()), 384)

    def test_rights(self) -> None:
        def right(**values: list[str]) -> Change:
            return lambda role: role["rules"].append({"apiGroups": [""], "verbs": ["list"]} | values)

        self.expect("Role", "kube-state-metrics", [
            ("not the agreed ones", right(resources=["secrets"])),
            ("not the agreed ones", lambda r: r["rules"][0]["verbs"].append("delete")),
            ("not the agreed ones", lambda r: r["rules"][0]["resources"].append("configmaps")),
            ("kind ClusterRole", put(kind="ClusterRole")),
            ("in another namespace", lambda r: r["metadata"].update(namespace="kube-system")),
        ])  # fmt: skip
        self.expect("RoleBinding", "kube-state-metrics", [
            ("given to somebody else", lambda b: b["subjects"].append({"kind": "Group", "name": "system:authenticated"})),
            ("given to somebody else", lambda b: b["roleRef"].update(kind="ClusterRole", name="view"))])  # fmt: skip
        self.expect("ServiceAccount", "kube-state-metrics", [("accounts", put(automountServiceAccountToken=True))])

    def test_pods(self) -> None:
        for name in rules.WORKLOADS:
            other = "grafana-secrets" if name != "grafana" else "postgres-secrets"
            self.expect("Deployment", name, [
                ("gets a Kubernetes token", pod(lambda p, n=name: p.update(automountServiceAccountToken=n != "kube-state-metrics"))),
                ("wrong user", pod(lambda p: p["securityContext"].update(runAsUser=0))),
                ("seccomp", pod(lambda p: p["securityContext"].pop("seccompProfile"))),
                ("pod setting", pod(put(hostNetwork=True))),
                ("volume type", pod(lambda p: p.setdefault("volumes", []).append({"name": "x", "hostPath": {"path": "/"}}))),
                ("size limit", pod(lambda p: p.setdefault("volumes", []).append({"name": "x", "emptyDir": {}}))),
                ("not the pinned one", container(put(image="eshop-local/prom/prometheus:latest"))),
                ("could be pulled", container(put(imagePullPolicy="Always"))),
                ("locked down", container(lambda c: c["securityContext"].update(readOnlyRootFilesystem=False))),
                ("more memory", container(lambda c: c["resources"]["limits"].update(memory="1Gi"))),
                ("more memory", container(lambda c: c["resources"]["limits"].pop("memory"))),
                ("CPU", container(lambda c: c["resources"]["requests"].pop("cpu"))),
                ("probe", container(lambda c: c.pop("livenessProbe"))),
                ("port of the host", container(lambda c: c["ports"][0].update(hostPort=9090))),
                ("other Secrets", container(lambda c, s=other: c.setdefault("envFrom", []).append({"secretRef": {"name": s}}))),
                ("written into", container(lambda c: c.setdefault("env", []).append({"name": "X_PASSWORD", "value": "x"}))),
                ("one pod", lambda d: d["spec"].update(replicas=2)),
            ])  # fmt: skip
        self.expect("Deployment", "prometheus", [
            ("24 hours or 512 MB", container(lambda c: c["args"].remove("--storage.tsdb.retention.size=512MB"))),
            ("other web pages", container(lambda c: c["args"].remove(ORIGIN))), ("other web pages", container(lambda c: c["args"].append("--web.cors.origin=.*"))),
            ("change its settings", container(lambda c: c["args"].append("--web.enable-admin-api")))])  # fmt: skip
        self.expect("Deployment", "jaeger", [("not the pinned one", container(put(image="jaeger")))], tracing=True)

    def test_objects(self) -> None:
        self.expect("Service", "prometheus", [("open to the outside", lambda s: s["spec"].update(type="NodePort")),
                                              ("another namespace", lambda s: s["metadata"].update(namespace="eshop"))])  # fmt: skip
        self.expect("Namespace", "monitoring", [("unsafe pods", lambda n: n["metadata"]["labels"].update(
            {"pod-security.kubernetes.io/enforce": "baseline"}))])  # fmt: skip
        self.expect("ConfigMap", next(d["metadata"]["name"] for d in manifests.documents() if d["kind"] == "ConfigMap"),
                    [("kind Secret", put(kind="Secret"))])  # fmt: skip

    def test_every_network_rule_is_compared(self) -> None:
        for tracing in (False, True):
            names = [d["metadata"]["name"] for d in manifests.documents(tracing=tracing) if d["kind"] == "NetworkPolicy"]
            for name in names:
                self.expect("NetworkPolicy", name, [
                    ("not the agreed one", lambda p: p["spec"].setdefault("ingress", []).append({})),
                    ("not the agreed one", lambda p: p["spec"]["podSelector"].update(matchLabels={"a": "b"})),
                    ("missing", put(kind="ConfigMap"))], tracing=tracing)  # fmt: skip

    def test_both_halves_of_each_connection_agree(self) -> None:
        """The charts let in what the monitoring lets out, and the other way round."""
        here, there = network.expected(tracing=False), charts.expected()
        for source, target, port in charts.FROM_MONITORING:
            self.assertEqual(here[f"{source}-to-{target}-out"]["egress"][0]["ports"], charts.tcp(port))
            self.assertEqual(there[f"{source}-to-{target}-in"]["ingress"][0]["ports"], charts.tcp(port))
        for source in charts.TO_COLLECTOR:
            self.assertIn(f"{source}-to-otel-collector-in", network.expected(tracing=True))
            self.assertIn(f"{source}-to-otel-collector-out", charts.expected(tracing=True))

    def test_the_proofs_use_their_own_namespace(self) -> None:
        text = manifests.text(application="eshop-proofs")
        for wrong in (".eshop.svc", "namespace: eshop\n", "metadata.name: eshop\n", "--namespaces=eshop,"):
            self.assertNotIn(wrong, text)
            self.assertIn(wrong, manifests.text())


if __name__ == "__main__":
    unittest.main()
