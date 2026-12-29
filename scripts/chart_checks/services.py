"""The Services must be exactly these (ADR-0027, owner's decision of 2026-12-27). Written by hand like network.py. This list
is the only place to approve another one: CI compares it with the charts, and scripts/gitops/admission.py makes the rules
of the API server from it."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .render import Document
from .rules import COMPONENT

NODE_PORT = 30080  # bound to 127.0.0.1 by kind-cluster.yaml


@dataclass(frozen=True)
class Approved:
    chart: str
    component: str  # whose pods it leads to
    port: int
    label: str = ""  # name of the port
    not_ready: bool = False  # also leads to pods that are not ready


APPROVED = {
    "backend": Approved("eshop-app", "backend", 8000, "http"),
    "backend-metrics": Approved("eshop-app", "backend", 9464, "metrics"),  # these three: who may call them is in network.py
    "worker-metrics": Approved("eshop-app", "worker", 9465, "metrics", not_ready=True),
    "watchdog-metrics": Approved("eshop-app", "watchdog", 9466, "metrics"),
    "frontend": Approved("eshop-app", "frontend", 3000, "http"),
    "mailpit": Approved("eshop-data", "mailpit", 1025, "smtp"),
    "postgres": Approved("eshop-data", "postgres", 5432),
    "redis": Approved("eshop-data", "redis", 6379),
}


def metrics() -> dict[str, Approved]:
    """The three that the owner approved on 2026-12-28 for Prometheus only (docs/SECURITY.md 16.1)."""
    return {name: item for name, item in APPROVED.items() if item.label == "metrics"}


def expected() -> dict[str, dict[str, Any]]:
    """Name of the Service -> its whole `spec`."""
    found = {}
    for name, item in APPROVED.items():
        entry = {"port": item.port, "targetPort": item.port} | ({"name": item.label} if item.label else {})
        spec: dict[str, Any] = {"selector": {COMPONENT: item.component, "app.kubernetes.io/name": item.chart}, "ports": [entry]}
        if item.not_ready:
            spec["publishNotReadyAddresses"] = True
        if name == "frontend":
            entry["nodePort"] = NODE_PORT
            spec |= {"type": "NodePort", "externalTrafficPolicy": "Local"}
        found[name] = spec
    return found


def differences(documents: list[Document]) -> list[str]:
    services = [d for d in documents if d["kind"] == "Service"]
    names, wanted = [d["metadata"]["name"] for d in services], expected()
    found = [] if sorted(names) == sorted(wanted) else ["Services: more or fewer than approved"]
    for service in services:
        name = service["metadata"]["name"]
        if service["spec"] != wanted.get(name):
            found.append(f"{name}: differs from the approved Service")
        if service["metadata"].get("namespace", "eshop") != "eshop":
            found.append(f"{name}: in another namespace")
    return found
