"""Which connections the NetworkPolicies allow, worked out from the rules like a policy agent does:
a pod selected by no policy is open, and both ends must agree. The live check is in cluster_proofs."""

from __future__ import annotations

import ipaddress
from itertools import product
from typing import Any

from .render import Document
from .rules import COMPONENT, USERS

POD_IP = "10.244.0.9"
PORTS = (53, 443, 1025, 3000, 5432, 6379, 8000, 8025)
OWN, OTHER, DNS = "eshop", "elsewhere", "kube-system"
# name -> (namespace, labels, address); no namespace: not a pod
PLACES: dict[str, tuple[str, dict[str, str], str]] = {
    **{name: (OWN, {COMPONENT: name}, POD_IP) for name in USERS},
    "stranger": (OWN, {COMPONENT: "stranger"}, POD_IP),
    "false frontend": (OTHER, {COMPONENT: "frontend"}, POD_IP),
    "dns": (DNS, {"k8s-app": "kube-dns"}, POD_IP),
    "outside": ("", {}, "172.18.0.1"),
    "kubernetes api": ("", {}, "10.96.0.1"),
}
ADR_0027 = {
    ("outside", "frontend", 3000), ("kubernetes api", "frontend", 3000),  # any address that is not a pod
    ("frontend", "backend", 8000),
    ("backend", "postgres", 5432), ("worker", "postgres", 5432), ("migrate", "postgres", 5432),
    ("backend", "redis", 6379), ("worker", "redis", 6379), ("worker", "mailpit", 1025),
    *((name, "dns", 53) for name in (*USERS, "stranger")),
}  # fmt: skip


def selects(selector: dict[str, Any], labels: dict[str, str]) -> bool:
    if selector.keys() - {"matchLabels"}:
        raise ValueError("only matchLabels is supported here")
    return bool(selector.get("matchLabels", {}).items() <= labels.items())


def matches(peer: dict[str, Any], place: tuple[str, dict[str, str], str]) -> bool:
    namespace, labels, address = place
    if block := peer.get("ipBlock"):
        ip = ipaddress.ip_address(address)
        return ip in ipaddress.ip_network(block["cidr"]) and not any(
            ip in ipaddress.ip_network(cidr) for cidr in block.get("except", [])
        )
    if not namespace:
        return False
    names = {"kubernetes.io/metadata.name": namespace}
    same = selects(peer["namespaceSelector"], names) if "namespaceSelector" in peer else namespace == OWN
    return same and selects(peer.get("podSelector", {}), labels)


def open_end(policies: list[Document], direction: str, end: str, other: str, port: int) -> bool:
    """True when the policies of `end` let this connection through in this direction."""
    namespace, labels, _ = PLACES[end]
    own = [p["spec"] for p in policies if namespace == OWN and direction in p["spec"]["policyTypes"]
           and selects(p["spec"]["podSelector"], labels)]  # fmt: skip
    if not own:
        return True
    side = "from" if direction == "Ingress" else "to"
    return any((not rule.get(side) or any(matches(peer, PLACES[other]) for peer in rule[side]))
               and (not rule.get("ports") or any(p["port"] <= port <= p.get("endPort", p["port"]) for p in rule["ports"]))
               for spec in own for rule in spec.get(direction.lower(), []))  # fmt: skip


def allowed(documents: list[Document]) -> set[tuple[str, str, int]]:
    """Every open connection that starts or ends in the application's namespace."""
    policies = [d for d in documents if d["kind"] == "NetworkPolicy"]
    return {(source, target, port) for source, target, port in product(PLACES, PLACES, PORTS)
            if source != target and OWN in (PLACES[source][0], PLACES[target][0])
            and open_end(policies, "Egress", source, target, port)
            and open_end(policies, "Ingress", target, source, port)}  # fmt: skip


def differences(documents: list[Document]) -> list[str]:
    found = allowed(documents)
    return [f"{text}: {source} to {target}:{port}" for text, group in
            (("open but not in ADR-0027", found - ADR_0027), ("closed but needed", ADR_0027 - found))
            for source, target, port in sorted(group)]  # fmt: skip
