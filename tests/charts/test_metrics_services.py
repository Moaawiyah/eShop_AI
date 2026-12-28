"""The conditions of the owner for the three metrics Services (2026-12-28, docs/SECURITY.md 16.1), read from the rendered charts:
inside the cluster only, to their own pods and port only, and who may connect."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from chart_checks import services
from chart_checks.render import local
from chart_checks.rules import COMPONENT

WANTED = {"backend-metrics": ("backend", 9464), "worker-metrics": ("worker", 9465), "watchdog-metrics": ("watchdog", 9466)}
CALLERS = {("backend", 9464): {"monitoring/prometheus", "eshop/watchdog"}, ("worker", 9465): {"monitoring/prometheus"},
           ("watchdog", 9466): {"monitoring/prometheus"}}  # fmt: skip
SPACE = "kubernetes.io/metadata.name"
RENDERED: list[dict[str, Any]] = []


def setUpModule() -> None:
    RENDERED.extend([*local("eshop-app"), *local("eshop-data")])


def caller(peer: dict[str, Any]) -> str:
    """`namespace/component`; anything wider than exactly that is shown as it is."""
    pods = peer.get("podSelector", {})
    space = peer.get("namespaceSelector", {"matchLabels": {SPACE: "eshop"}})
    exact = [list(pods.get("matchLabels", {})), list(space.get("matchLabels", {})), len(pods), len(space)] == [[COMPONENT], [SPACE], 1, 1]
    if exact and set(peer) <= {"podSelector", "namespaceSelector"}:
        return f"{space['matchLabels'][SPACE]}/{pods['matchLabels'][COMPONENT]}"
    return f"wider than one kind of pod: {peer}"


def callers(documents: list[dict[str, Any]], component: str, port: int) -> set[str]:
    """Everybody whom any policy lets in to this port. A rule without ports or without callers is one for all."""
    found = set()
    for spec in (d["spec"] for d in documents if d["kind"] == "NetworkPolicy"):
        labels = spec["podSelector"].get("matchLabels", {})
        if labels.get(COMPONENT, component) != component:
            continue
        for rule in spec.get("ingress") or []:
            ports = rule.get("ports") or [{}]
            if any(p.get("port", port) == port or "endPort" in p for p in ports):
                found |= {caller(peer) for peer in rule.get("from") or [{}]}
    return found


class MetricsServices(unittest.TestCase):
    def test_these_three_and_no_other(self) -> None:
        self.assertEqual({name: (item.component, item.port) for name, item in services.metrics().items()}, WANTED)
        leading = {d["metadata"]["name"] for d in RENDERED if d["kind"] == "Service"
                   for p in d["spec"]["ports"] if p["targetPort"] in {port for _, port in WANTED.values()}}  # fmt: skip
        self.assertEqual(leading, set(WANTED))

    def test_inside_the_cluster_to_their_own_pods_only(self) -> None:
        for service in (d for d in RENDERED if d["kind"] == "Service" and d["metadata"]["name"] in WANTED):
            component, port = WANTED[service["metadata"]["name"]]
            spec = dict(service["spec"])
            self.assertEqual(spec.pop("type", "ClusterIP"), "ClusterIP")
            self.assertEqual(spec.pop("selector"), {COMPONENT: component, "app.kubernetes.io/name": "eshop-app"})
            self.assertEqual(spec.pop("ports"), [{"name": "metrics", "port": port, "targetPort": port}])
            self.assertEqual(spec, {"publishNotReadyAddresses": True} if component == "worker" else {})  # nothing else at all

    def test_only_prometheus_and_for_the_api_also_the_watchdog_may_connect(self) -> None:
        for (component, port), wanted in CALLERS.items():
            self.assertEqual(callers(RENDERED, component, port), wanted, component)

    def test_a_wider_rule_is_noticed(self) -> None:
        for rule in ({}, {"from": [{"podSelector": {}}], "ports": [{"port": 9464}]}, {"from": [{"namespaceSelector": {}}]},
                     {"from": [{"podSelector": {"matchLabels": {COMPONENT: "frontend"}}}], "ports": [{"port": 9000, "endPort": 9999}]}):  # fmt: skip
            policy = {"kind": "NetworkPolicy", "spec": {"podSelector": {}, "ingress": [rule]}}
            self.assertNotEqual(callers([*RENDERED, policy], "backend", 9464), CALLERS["backend", 9464], rule)


if __name__ == "__main__":
    unittest.main()
