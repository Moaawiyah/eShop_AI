"""The NetworkPolicies must be exactly these (ADR-0027). The comparison is literal, so any other peer, port,
address range or policy is refused, whether or not somebody thought of it. This list is written by hand and
not derived from the charts. Whether the cluster enforces the rules is a question for the live check."""

from __future__ import annotations

from typing import Any

from .render import Document
from .rules import COMPONENT

GROUP = "networking.k8s.io"
POD_RANGE = "10.244.0.0/16"  # of the local cluster; compared with kind-cluster.yaml in tests/charts
CONNECTIONS = (
    ("frontend", "backend", 8000), ("watchdog", "backend", 9464),
    ("watchdog", "postgres", 5432), ("watchdog", "redis", 6379),
    ("backend", "postgres", 5432), ("worker", "postgres", 5432), ("migrate", "postgres", 5432),
    ("backend", "redis", 6379), ("worker", "redis", 6379), ("worker", "mailpit", 1025),
)  # fmt: skip
# With the namespace `monitoring` (ADR-0028): from there, to here, port. The other halves: scripts/monitoring/network.py.
FROM_MONITORING = (("prometheus", "backend", 9464), ("prometheus", "worker", 9465), ("prometheus", "watchdog", 9466),
                   ("alertmanager", "mailpit", 1025))  # fmt: skip
TO_COLLECTOR = ("backend", "worker")  # port 4318, only while tracing is on


def pods(component: str) -> dict[str, Any]:
    return {"podSelector": {"matchLabels": {COMPONENT: component}}}


def tcp(port: int) -> list[dict[str, Any]]:
    return [{"port": port, "protocol": "TCP"}]


def elsewhere(namespace: str, component: str) -> dict[str, Any]:
    return {"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": namespace}}, **pods(component)}


def expected(*, tracing: bool = False) -> dict[str, dict[str, Any]]:
    """Name of the policy -> its whole `spec`."""
    closed = {"podSelector": {}, "policyTypes": ["Ingress", "Egress"]}
    dns = {"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "kube-system"}},
           "podSelector": {"matchLabels": {"k8s-app": "kube-dns"}}}  # fmt: skip
    visitors = {"ipBlock": {"cidr": "0.0.0.0/0", "except": [POD_RANGE]}}
    policies: dict[str, dict[str, Any]] = {
        "eshop-data-default-deny": closed,
        "eshop-app-default-deny": closed,
        "all-to-dns": {"podSelector": {}, "policyTypes": ["Egress"],
                       "egress": [{"to": [dns], "ports": [{"port": 53, "protocol": "UDP"}, *tcp(53)]}]},
        "outside-to-frontend-in": {**pods("frontend"), "policyTypes": ["Ingress"],
                                   "ingress": [{"from": [visitors], "ports": tcp(3000)}]},
    }  # fmt: skip
    for source, target, port in CONNECTIONS:
        policies[f"{source}-to-{target}-out"] = {
            **pods(source), "policyTypes": ["Egress"], "egress": [{"to": [pods(target)], "ports": tcp(port)}]}  # fmt: skip
        policies[f"{source}-to-{target}-in"] = {
            **pods(target), "policyTypes": ["Ingress"], "ingress": [{"from": [pods(source)], "ports": tcp(port)}]}  # fmt: skip
    for source, target, port in FROM_MONITORING:
        policies[f"{source}-to-{target}-in"] = {**pods(target), "policyTypes": ["Ingress"],
            "ingress": [{"from": [elsewhere("monitoring", source)], "ports": tcp(port)}]}  # fmt: skip
    for source in TO_COLLECTOR if tracing else ():
        policies[f"{source}-to-otel-collector-out"] = {**pods(source), "policyTypes": ["Egress"],
            "egress": [{"to": [elsewhere("monitoring", "otel-collector")], "ports": tcp(4318)}]}  # fmt: skip
    return policies


def approved() -> dict[str, dict[str, Any]]:
    """Every policy that may exist in the cluster, now or later. The two for traces are there only while traces are on; the API
    server knows them all the time (scripts/gitops/admission.py), so switching traces on needs no change of its rules."""
    return expected(tracing=True)


def differences(documents: list[Document], *, tracing: bool = False) -> list[str]:
    policies = [d for d in documents if d["kind"] == "NetworkPolicy"]
    names = [d["metadata"]["name"] for d in policies]
    wanted = expected(tracing=tracing)
    found = [f"{name}: missing" for name in wanted if name not in names]
    found += [f"{name}: exists twice" for name in sorted(set(names)) if names.count(name) > 1]
    for policy in policies:
        name = policy["metadata"]["name"]
        if name not in wanted:
            found.append(f"{name}: not in ADR-0027")
        elif policy["spec"] != wanted[name]:
            found.append(f"{name}: differs from ADR-0027")
        if policy["metadata"].get("namespace", "eshop") != "eshop":
            found.append(f"{name}: in another namespace")
    return found
