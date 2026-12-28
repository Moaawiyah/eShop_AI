"""Exactly these objects, and nothing in them that nobody listed (ADR-0027). Written by hand like network.py: a new
object is approved by adding it here. The NetworkPolicies are compared one by one in network.py, the Services in
services.py; here they only have to be plain."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterator
from typing import Any

from .render import Document

COMPONENT = "app.kubernetes.io/component"
POLICY = ("networking.k8s.io/v1", "NetworkPolicy")
# Chart -> (apiVersion, kind, name, component)
OBJECTS: dict[str, set[tuple[str, str, str, str]]] = {
    "eshop-data": {
        ("apps/v1", "StatefulSet", "postgres", "postgres"), ("v1", "Service", "postgres", "postgres"),
        ("v1", "ConfigMap", "postgres-init", "postgres"), ("v1", "ConfigMap", "postgres-no-gosu", "postgres"),
        ("apps/v1", "Deployment", "redis", "redis"), ("v1", "Service", "redis", "redis"), ("v1", "ConfigMap", "redis-start", "redis"),
        ("apps/v1", "Deployment", "mailpit", "mailpit"), ("v1", "Service", "mailpit", "mailpit"),
    },
    "eshop-app": {
        ("batch/v1", "Job", "migrate", "migrate"), ("apps/v1", "Deployment", "worker", "worker"),
        ("apps/v1", "Deployment", "backend", "backend"), ("v1", "Service", "backend", "backend"),
        ("apps/v1", "Deployment", "frontend", "frontend"), ("v1", "Service", "frontend", "frontend"),
        ("v1", "PersistentVolumeClaim", "media", "media"),
        ("apps/v1", "Deployment", "watchdog", "watchdog"),  # SHOP-090, and three Services for its numbers and Prometheus (SHOP-089)
        *(("v1", "Service", f"{name}-metrics", name) for name in ("backend", "worker", "watchdog")),
    },
}  # fmt: skip
# The only annotations. Any other one could be a hook, which runs at another time than it seems to.
ANNOTATIONS = {
    "migrate": {"helm.sh/hook": "pre-install,pre-upgrade", "helm.sh/hook-delete-policy": "before-hook-creation"},
    "media": {"helm.sh/resource-policy": "keep"},
}
# Those for Argo CD, in the charts themselves (SHOP-087): what it must not remove, because it is data or because it has no right to.
KEEP, STAY = ({"argocd.argoproj.io/sync-options": value} for value in ("Prune=false,Delete=false", "Prune=false"))
ARGO_CD: dict[tuple[str, str], dict[str, str]] = {
    ("StatefulSet", "postgres"): KEEP, ("PersistentVolumeClaim", "media"): KEEP,
    ("NetworkPolicy", "eshop-data-default-deny"): KEEP, ("NetworkPolicy", "eshop-app-default-deny"): KEEP,
    ("Service", "backend"): STAY, ("Service", "frontend"): STAY,
    ("Service", "backend-metrics"): STAY, ("Service", "worker-metrics"): STAY, ("Service", "watchdog-metrics"): STAY,
}  # fmt: skip
POD_ANNOTATIONS = {"redis": {"checksum/start"}}
PARTS = {"apiVersion", "kind", "metadata", "spec", "data"}
SPEC = {
    "Deployment": {"replicas", "selector", "strategy", "template"},
    "StatefulSet": {"replicas", "selector", "serviceName", "template", "volumeClaimTemplates"},
    "Job": {"backoffLimit", "activeDeadlineSeconds", "template"},
}
Annotations = dict[tuple[str, str], dict[str, str]]  # (kind, name) or (kind, "*") -> more annotations, for example of Argo CD
Workload = tuple[str, Document]


def pod_template(document: Document) -> dict[str, Any] | None:
    """The pod (`metadata` and `spec`) that any kind of object starts, also one that is not allowed here."""
    spec = document.get("spec") or {}
    if document.get("kind") == "Pod":
        return document
    template: dict[str, Any] | None = spec.get("template") or (spec.get("jobTemplate") or {}).get("spec", {}).get("template")
    return template


def pods(documents: list[Document]) -> Iterator[Workload]:
    """Component -> object, for everything that starts pods. A list, not a dictionary: two objects that claim the same
    component are both checked."""
    for document in documents:
        if (template := pod_template(document)) is not None:
            yield (template.get("metadata", {}).get("labels") or {}).get(COMPONENT, "?"), document


def duplicates(documents: list[Document]) -> list[str]:
    return [f"{name}: {count} workloads use this component" for name, count in Counter(n for n, _ in pods(documents)).items() if count > 1]


def labels(chart: str, component: str) -> dict[str, str]:
    return selector(chart, component) | {"app.kubernetes.io/instance": chart, "app.kubernetes.io/managed-by": "Helm",
                                         "app.kubernetes.io/part-of": "eshop"}  # fmt: skip


def selector(chart: str, component: str) -> dict[str, str]:
    return {"app.kubernetes.io/name": chart, COMPONENT: component}


def differences(chart: str, documents: list[Document], annotations: Annotations | None = None) -> list[str]:
    """The list of one chart against OBJECTS. `annotations`: the approved ones besides ANNOTATIONS, otherwise ARGO_CD."""
    more = ARGO_CD if annotations is None else annotations
    found, listed = [], []
    for document in documents:
        metadata, kind = document["metadata"], document["kind"]
        version, name = document.get("apiVersion", ""), metadata["name"]
        own = metadata.get("labels") or {}
        policy = (version, kind) == POLICY
        component = own.get(COMPONENT, "")
        if not policy:
            listed.append((version, kind, name, component))
        wanted = {"app.kubernetes.io/part-of": "eshop"} if policy else labels(chart, component)
        approved = {} if policy or kind == "Service" else ANNOTATIONS.get(name, {})
        approved = approved | more.get((kind, name), more.get((kind, "*"), {}))
        checks = {
            "labels differ": own == wanted,
            "annotations differ": (metadata.get("annotations") or {}) == approved,
            "in another namespace": metadata.get("namespace", "eshop") == "eshop",
            "part of the object is not allowed": document.keys() <= PARTS
            and metadata.keys() <= {"name", "namespace", "labels", "annotations"},
        }  # fmt: skip
        found += [f"{kind} {name}: {text}" for text, passed in checks.items() if not passed]
        found += workload_differences(chart, component, document)
    for entry, count in Counter(listed).items():
        if entry not in OBJECTS[chart]:
            found.append(f"{entry[1]} {entry[2]} ({entry[0]}, component {entry[3] or 'none'}): not approved in {chart}")
        elif count > 1:
            found.append(f"{entry[1]} {entry[2]}: exists {count} times")
    return found + [f"{kind} {name}: missing in {chart}" for _, kind, name, _ in sorted(OBJECTS[chart] - set(listed))]


def workload_differences(chart: str, component: str, document: Document) -> list[str]:
    template = pod_template(document)
    if template is None:
        return []
    kind, name, spec = document["kind"], document["metadata"]["name"], document["spec"]
    metadata = template.get("metadata") or {}
    claims = [claim["metadata"]["name"] for claim in spec.get("volumeClaimTemplates", [])]
    checks = {
        "labels of the pod differ": metadata.get("labels") == labels(chart, component),
        "annotations of the pod differ": set(metadata.get("annotations") or {}) == POD_ANNOTATIONS.get(component, set())
        and metadata.keys() <= {"labels", "annotations"},
        "selects other pods": kind == "Job" or spec.get("selector") == {"matchLabels": selector(chart, component)},
        "setting of the workload is not allowed": spec.keys() <= SPEC.get(kind, set()),
        "brings another volume": claims == (["data"] if component == "postgres" else []),
    }  # fmt: skip
    return [f"{kind} {name}: {text}" for text, passed in checks.items() if not passed]
