"""The NetworkPolicies of the namespace `monitoring` must be exactly these (ADR-0028). Written by hand and not derived from
the manifests, like scripts/chart_checks/network.py, which holds the other half of each connection with the application."""

from __future__ import annotations

from typing import Any

from chart_checks.network import FROM_MONITORING, TO_COLLECTOR, elsewhere, pods, tcp
from chart_checks.render import Document
from gitops.install import API_SERVER

INSIDE = (("prometheus", "alertmanager", 9093), ("prometheus", "kube-state-metrics", 8080), ("grafana", "prometheus", 9090))
TRACES = (("otel-collector", "jaeger", 4317),)
Spec = dict[str, Any]


def way_out(source: str, peer: Spec, port: int) -> Spec:
    return {**pods(source), "policyTypes": ["Egress"], "egress": [{"to": [peer], "ports": tcp(port)}]}


def way_in(target: str, peer: Spec, port: int) -> Spec:
    return {**pods(target), "policyTypes": ["Ingress"], "ingress": [{"from": [peer], "ports": tcp(port)}]}


def pairs(connections: tuple[tuple[str, str, int], ...]) -> dict[str, Spec]:
    found = {f"{one}-to-{other}-out": way_out(one, pods(other), port) for one, other, port in connections}
    return found | {f"{one}-to-{other}-in": way_in(other, pods(one), port) for one, other, port in connections}


def expected(*, tracing: bool) -> dict[str, Spec]:
    """Name of the policy -> its whole `spec`, for one of the two folders."""
    if tracing:
        return pairs(TRACES) | {f"{one}-to-otel-collector-in": way_in("otel-collector", elsewhere("eshop", one), 4318)
                                for one in TO_COLLECTOR}  # fmt: skip
    dns = {"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "kube-system"}},
           "podSelector": {"matchLabels": {"k8s-app": "kube-dns"}}}  # fmt: skip
    controller = {"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "argocd"}},
                  "podSelector": {"matchLabels": {"app.kubernetes.io/name": "argocd-application-controller"}}}  # fmt: skip
    api = {"ipBlock": {"cidr": API_SERVER}}  # stands for the one address of the Kubernetes API, which `up` fills in
    return pairs(INSIDE) | {f"{one}-to-{other}-out": way_out(one, elsewhere("eshop", other), port)
                            for one, other, port in FROM_MONITORING} | {
        "default-deny": {"podSelector": {}, "policyTypes": ["Ingress", "Egress"]},
        "all-to-dns": {"podSelector": {}, "policyTypes": ["Egress"],
                       "egress": [{"to": [dns], "ports": [{"port": 53, "protocol": "UDP"}, *tcp(53)]}]},
        "prometheus-to-argocd-out": way_out("prometheus", controller, 8082),
        "kube-state-metrics-to-api-out": way_out("kube-state-metrics", api, 6443),
    }  # fmt: skip


def differences(documents: list[Document], *, tracing: bool = False) -> list[str]:
    policies = [d for d in documents if d["kind"] == "NetworkPolicy"]
    names, wanted = [d["metadata"]["name"] for d in policies], expected(tracing=tracing)
    found = [f"network policy {name}: missing" for name in wanted if name not in names]
    found += [f"network policy {name}: exists twice" for name in sorted(set(names)) if names.count(name) > 1]
    for policy in policies:
        name = policy["metadata"]["name"]
        if policy["spec"] != wanted.get(name) or policy["metadata"].get("namespace") != "monitoring":
            found.append(f"network policy {name}: not the agreed one")
    return found
