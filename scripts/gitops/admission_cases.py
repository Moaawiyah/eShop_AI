"""Forbidden Services and network policies (SHOP-087, docs/SECURITY.md 16.1). tests/admission sends each of them to a real API
server in CI, and the live proofs send them to the cluster, directly and through an Application."""

from __future__ import annotations

import copy
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any

from chart_checks import network, services
from chart_checks.rules import COMPONENT

from .admission import Object, policy, service

EVERYBODY = {"ipBlock": {"cidr": "0.0.0.0/0"}}


@dataclass(frozen=True)
class Case:
    text: str
    reason: str  # part of the message of the rule that has to refuse it
    manifest: Object
    update: bool = True  # False: as a change of the approved object, Kubernetes itself refuses it or keeps the old value


def changed(base: Object, change: Callable[[Any], Any]) -> Object:
    result = copy.deepcopy(base)
    change(result["spec"])
    return result


def put(**values: Any) -> Callable[[Any], Any]:
    return lambda spec: spec.update(values)


def port(**values: Any) -> Callable[[Any], Any]:
    return lambda spec: spec["ports"][0].update(values)


def service_cases() -> Iterator[Case]:
    external = {"type": "ExternalName", "externalName": "db.example.test"}
    changes: list[tuple[str, str, str, Callable[[Any], Any]]] = [
        ("backend", "a LoadBalancer", "only `frontend` may be a NodePort", put(type="LoadBalancer")),
        ("frontend", "the storefront as a LoadBalancer", "only `frontend` may be a NodePort", put(type="LoadBalancer")),
        ("postgres", "the database on a port of the node", "only `frontend` may be a NodePort", put(type="NodePort")),
        ("redis", "Redis on the approved port of the node", "only `frontend`", lambda s: (s.update(type="NodePort"), port(nodePort=30080)(s))),
        ("mailpit", "a Service that leads to another host", "only `frontend`", put(**external)),
        ("redis", "an external address", "no address outside", put(externalIPs=["203.0.113.7"])),
        ("backend", "a load balancer address", "no address outside", put(loadBalancerIP="203.0.113.7")),
        ("frontend", "another port of the node", "the port of the node", port(nodePort=30081)),
        ("frontend", "a port of the node chosen by Kubernetes", "the port of the node", lambda s: s["ports"][0].pop("nodePort")),
        ("frontend", "the storefront without a port of the node", "only `frontend`",
         lambda s: (s.update(type="ClusterIP"), s.pop("externalTrafficPolicy"), s["ports"][0].pop("nodePort"))),
        ("frontend", "visitors without their address", "must keep the address", put(externalTrafficPolicy="Cluster")),
        ("frontend", "a second port", "the port is not", lambda s: (s["ports"][0].update(name="http"),
                                                                    s["ports"].append({"name": "x", "port": 8000, "nodePort": 30081}))),
        ("backend", "another port", "the port is not", port(port=8001)),
        ("backend", "another port of the pod", "the port is not", port(targetPort=9100)),
        ("backend", "a named port of the pod", "the port is not", port(targetPort="http")),
        ("postgres", "UDP", "the port is not", port(protocol="UDP")),
        ("backend", "a Service that leads to the database", "the selector is not",
         put(selector={COMPONENT: "postgres", "app.kubernetes.io/name": "eshop-data"})),
        ("frontend", "the storefront port that leads to the backend", "the selector is not",
         put(selector={COMPONENT: "backend", "app.kubernetes.io/name": "eshop-app"})),
        ("backend", "a wider selector", "the selector is not", put(selector={"app.kubernetes.io/name": "eshop-app"})),
        ("postgres", "no selector, for addresses by hand", "the selector is not", lambda s: s.pop("selector")),
        ("redis", "a Service without an address", "without an address", put(clusterIP="None")),
        ("postgres", "pods that are not ready", "without an address", put(publishNotReadyAddresses=True)),
    ]  # fmt: skip
    new_only = {"Redis on the approved port of the node", "a port of the node chosen by Kubernetes", "a Service without an address"}
    for name, text, reason, change in changes:
        yield Case(f"{name}: {text}", reason, changed(service(name), change), text not in new_only)
    yield Case("an unknown Service", "name is not approved", service("backend") | {"metadata": {"name": "extra", "namespace": "eshop"}})


def metrics_cases() -> Iterator[Case]:
    """The same for each of the three metrics Services, which the owner approved separately (docs/SECURITY.md 16.1)."""
    for name, item in services.metrics().items():
        other = "worker" if item.component == "backend" else "backend"
        changes: list[tuple[str, str, Callable[[Any], Any]]] = [
            ("a LoadBalancer", "only `frontend` may be a NodePort", put(type="LoadBalancer")),
            ("a port of the node", "only `frontend` may be a NodePort", put(type="NodePort")),
            ("another host", "only `frontend`", put(type="ExternalName", externalName="db.example.test")),
            ("an external address", "no address outside", put(externalIPs=["203.0.113.7"])),
            ("another port", "the port is not", port(port=item.port + 10)),
            ("another port of the pod", "the port is not", port(targetPort=8000)),
            ("a second port", "the port is not", lambda s: s["ports"].append({"name": "x", "port": 8000, "targetPort": 8000})),
            ("the pods of another process", "the selector is not", put(selector={COMPONENT: other, "app.kubernetes.io/name": item.chart})),
            ("a wider selector", "the selector is not", lambda s: s["selector"].pop(COMPONENT)),
        ]
        for text, reason, change in changes:
            yield Case(f"{name}: {text}", reason, changed(service(name), change))
        yield Case(f"{name} under another name", "name is not approved", service(name) | {"metadata": {"name": f"{name}-2", "namespace": "eshop"}})


def small_changes(way: str, side: str) -> Iterator[tuple[str, Callable[[Any], Any]]]:
    """Easy to overlook in a review, so they are tried on every policy that allows something."""
    other = "egress" if way == "ingress" else "ingress"
    yield "a range of ports", lambda s: s[way][0]["ports"][0].update(endPort=65535)
    yield "SCTP", lambda s: s[way][0]["ports"][0].update(protocol="SCTP")
    yield "one more peer", lambda s: s[way][0][side].append(EVERYBODY)
    yield "one more port", lambda s: s[way][0]["ports"].append({"port": 22, "protocol": "TCP"})
    yield "a rule for the other direction", lambda s: s.update({other: [{}]})
    yield "other pods", lambda s: s.update(podSelector={"matchLabels": {COMPONENT: "mailpit", "x": "y"}})

    def expression(key: str) -> Callable[[Any], Any]:
        more = {"matchExpressions": [{"key": "x", "operator": "DoesNotExist"}]}
        return lambda s: s[way][0][side][0].update({key: s[way][0][side][0].get(key, {}) | more})

    if way == "egress":  # the peer of `outside-to-frontend-in` is an address, which Kubernetes never combines with these
        yield "a peer by expression", expression("podSelector")
        yield "a namespace by expression", expression("namespaceSelector")


def policy_cases() -> Iterator[Case]:
    everything = {name: spec for name, spec in network.approved().items()}
    for name in everything:  # the two mistakes that open the most, in every policy
        yield Case(f"{name}: lets everybody in", "eshop admission", policy(name, everything[name] | {"policyTypes": ["Ingress"], "ingress": [{}]}))
        yield Case(f"{name}: leads everywhere", "eshop admission", policy(name, everything[name] | {"policyTypes": ["Egress"], "egress": [{}]}))
    for name, spec in everything.items():
        for way, side in (("ingress", "from"), ("egress", "to")):
            for text, change in small_changes(way, side) if way in spec else ():
                yield Case(f"{name}: {text}", "eshop admission", changed(policy(name), change))
    into, out, visitors, dns, deny = "worker-to-redis-in", "worker-to-redis-out", "outside-to-frontend-in", "all-to-dns", "eshop-app-default-deny"

    def rule(way: str, side: str, value: Any) -> Callable[[Any], Any]:
        return lambda spec: spec[way][0].update({side: value})

    peer = {"podSelector": {"matchLabels": {COMPONENT: "worker"}}}
    changes: list[tuple[str, str, str, Callable[[Any], Any]]] = [
        (into, "every pod", "more or other callers", rule("ingress", "from", [{"podSelector": {}}])),
        (into, "every namespace", "more or other callers", rule("ingress", "from", [{"namespaceSelector": {}}])),
        (into, "the caller in every namespace", "more or other callers", rule("ingress", "from", [peer | {"namespaceSelector": {}}])),
        (into, "a second caller", "more or other callers", rule("ingress", "from", [peer, EVERYBODY])),
        (into, "another caller", "more or other callers", rule("ingress", "from", [{"podSelector": {"matchLabels": {COMPONENT: "frontend"}}}])),
        (into, "callers by expression", "more or other callers",
         rule("ingress", "from", [{"podSelector": peer["podSelector"] | {"matchExpressions": [{"key": "x", "operator": "DoesNotExist"}]}}])),
        (into, "no callers named", "more or other callers", lambda s: s["ingress"][0].pop("from")),
        (into, "every port", "more or other callers", lambda s: s["ingress"][0].pop("ports")),
        (into, "a range of ports", "more or other callers", rule("ingress", "ports", [{"port": 6379, "endPort": 65535, "protocol": "TCP"}])),
        (into, "another port", "more or other callers", rule("ingress", "ports", [{"port": 22, "protocol": "TCP"}])),
        (into, "another protocol", "more or other callers", rule("ingress", "ports", [{"port": 6379, "protocol": "UDP"}])),
        (into, "a second rule", "other pods or directions", lambda s: s["ingress"].append({"from": [EVERYBODY]})),
        (into, "both directions", "other pods or directions", lambda s: s.update(policyTypes=["Ingress", "Egress"], egress=[{}])),
        (into, "other pods", "other pods or directions", put(podSelector={"matchLabels": {COMPONENT: "postgres"}})),
        (into, "every receiving pod", "other pods or directions", put(podSelector={})),
        (into, "pods by expression", "component label only",
         put(podSelector={"matchLabels": {COMPONENT: "redis"}, "matchExpressions": [{"key": "x", "operator": "Exists"}]})),
        (out, "the internet", "more or other targets", rule("egress", "to", [EVERYBODY])),
        (out, "another target", "more or other targets", rule("egress", "to", [{"podSelector": {"matchLabels": {COMPONENT: "backend"}}}])),
        (out, "every port", "more or other targets", lambda s: s["egress"][0].pop("ports")),
        (visitors, "pods as visitors", "reach the storefront only", rule("ingress", "from", [EVERYBODY])),
        (visitors, "a smaller exception", "reach the storefront only",
         rule("ingress", "from", [{"ipBlock": {"cidr": "0.0.0.0/0", "except": ["10.244.0.0/24"]}}])),
        (visitors, "another range", "reach the storefront only",
         rule("ingress", "from", [{"ipBlock": {"cidr": "10.0.0.0/8", "except": ["10.244.0.0/16"]}}])),
        (visitors, "visitors of the backend", "reach the storefront only", put(podSelector={"matchLabels": {COMPONENT: "backend"}})),
        (visitors, "another port", "reach the storefront only", rule("ingress", "ports", [{"port": 8000, "protocol": "TCP"}])),
        (dns, "every port", "cluster DNS only", lambda s: s["egress"][0].pop("ports")),
        (dns, "another port", "cluster DNS only", rule("egress", "ports", [{"port": 443, "protocol": "TCP"}])),
        (dns, "a second port", "cluster DNS only",
         rule("egress", "ports", [{"port": 53, "protocol": "UDP"}, {"port": 443, "protocol": "TCP"}])),
        (dns, "all of kube-system", "cluster DNS only", lambda s: s["egress"][0]["to"][0].pop("podSelector")),
        (dns, "a DNS server outside", "cluster DNS only", rule("egress", "to", [EVERYBODY])),
        (dns, "one more rule", "cluster DNS only", lambda s: s["egress"].append({"to": [EVERYBODY]})),
        (deny, "one direction only", "close every pod in both", put(policyTypes=["Ingress"])),
        (deny, "an open rule for callers", "close every pod in both", put(ingress=[{}])),
        (deny, "an open rule for targets", "close every pod in both", put(egress=[{}])),
        (deny, "some pods only", "close every pod in both", put(podSelector={"matchLabels": {COMPONENT: "backend"}})),
    ]  # fmt: skip
    for name, text, reason, change in changes:
        yield Case(f"{name}: {text}", reason, changed(policy(name), change))
    yield Case("an unknown policy", "policy name is not approved", policy("extra", {"podSelector": {}, "policyTypes": ["Ingress"]}))
    yield Case("an unknown connection", "policy name is not approved", policy("worker-to-backend-in", everything["frontend-to-backend-in"]))


def cases() -> list[Case]:
    return [*service_cases(), *metrics_cases(), *policy_cases()]
