"""What every rendered object must fulfil (ADR-0027, risks K1, K4, K5, K7 and K8). Each function returns
its findings as text; an empty list means that the charts pass."""

from __future__ import annotations

import re
from typing import Any

from .probes import probe_problems
from .render import Document

COMPONENT = "app.kubernetes.io/component"
USERS = {"postgres": 999, "redis": 999, "mailpit": 1000, "backend": 10001, "worker": 10001, "migrate": 10001,
         "frontend": 1000}  # fmt: skip
SECRETS = {name: {f"{name}-secrets"} for name in ("postgres", "redis", "backend", "worker", "migrate")}
KINDS = {"ConfigMap", "Deployment", "Job", "NetworkPolicy", "PersistentVolumeClaim", "Service", "StatefulSet"}
COMMIT_IMAGE = re.compile(r"[a-z0-9./:-]+/(backend|frontend):([0-9a-f]{12}|[0-9a-f]{40})")
VERSION_IMAGE = re.compile(r"[a-z0-9./-]+/(postgres|redis|mailpit):v?\d+\.\d+[\w.-]*")
SECRET_NAME = re.compile(r"PASSWORD|SECRET|TOKEN|SALT|CREDENTIAL|_KEY$|^KEY$", re.I)
LOCKED = {"allowPrivilegeEscalation": False, "readOnlyRootFilesystem": True, "capabilities": {"drop": ["ALL"]}}
VOLUMES = {"emptyDir", "configMap", "persistentVolumeClaim"}
POD_SETTINGS = {"containers", "volumes", "securityContext", "enableServiceLinks", "automountServiceAccountToken",
                "terminationGracePeriodSeconds", "restartPolicy"}  # fmt: skip
CONNECTION_LIMIT = 80
MEDIA_CLAIM = "media"
BACKEND_URL = "http://backend:8000"  # the Service; any other address would leave the network rules


def workloads(documents: list[Document]) -> dict[str, Document]:
    return {d["spec"]["template"]["metadata"]["labels"].get(COMPONENT, "?"): d
            for d in documents if "template" in d.get("spec", {})}  # fmt: skip


def pod_problems(name: str, workload: Document) -> list[str]:
    pod = workload["spec"]["template"]["spec"]
    security = pod.get("securityContext", {})
    checks = {
        "service links are on": pod.get("enableServiceLinks") is False,
        "gets a Kubernetes token": pod.get("automountServiceAccountToken") is False and "serviceAccountName" not in pod,
        "wrong or missing numeric user": security.get("runAsUser") == USERS.get(name, -1),
        "may run as root": security.get("runAsNonRoot") is True and security.get("runAsGroup") not in (None, 0),
        "no RuntimeDefault seccomp": security.get("seccompProfile") == {"type": "RuntimeDefault"},
        "pod setting is not allowed": pod.keys() <= POD_SETTINGS,  # hostNetwork, shareProcessNamespace, ...
        "volume type not allowed": all(volume.keys() - {"name"} <= VOLUMES for volume in pod.get("volumes", [])),
        "emptyDir without a size limit": all("sizeLimit" in v["emptyDir"] for v in pod.get("volumes", []) if "emptyDir" in v),
    }  # fmt: skip
    problems = [f"{name}: {text}" for text, passed in checks.items() if not passed]
    for container in pod["containers"] + pod.get("initContainers", []) + pod.get("ephemeralContainers", []):
        problems += container_problems(name, container) + probe_problems(name, container)
    return problems


def container_problems(name: str, container: dict[str, Any]) -> list[str]:
    resources = container.get("resources", {})
    image = container["image"]
    sources = container.get("envFrom", [])
    held = {source["secretRef"]["name"] for source in sources if "secretRef" in source}
    env = container.get("env", [])
    checks = {
        "container is not locked down": container.get("securityContext") == LOCKED,
        "image is not pinned to a commit or version": bool(COMMIT_IMAGE.fullmatch(image) or VERSION_IMAGE.fullmatch(image)),
        "image could be pulled": container.get("imagePullPolicy") == "Never",
        "requests or limits are missing": all({"cpu", "memory"} <= resources.get(k, {}).keys() for k in ("requests", "limits")),
        "debug mode is on": settings(container).get("APP_DEBUG", "false") == "false",
        "port of the host": not any("hostPort" in port for port in container.get("ports", [])),
        "holds other Secrets than its own": held == SECRETS.get(name, set()),
        "takes single keys from a Secret": not any("secretKeyRef" in entry.get("valueFrom", {}) for entry in env),
        "secret written into the manifest": not any(looks_secret(e["name"], e.get("value", "")) for e in env),
    }  # fmt: skip
    return [f"{name}: {text}" for text, passed in checks.items() if not passed]


def settings(container: dict[str, Any]) -> dict[str, str]:
    return {entry["name"]: entry.get("value", "") for entry in container.get("env", [])}


def looks_secret(name: str, value: str) -> bool:
    return bool(value) and bool(SECRET_NAME.search(name) or re.search(r"://[^/\s]*:[^/\s]*@", value))


def object_problems(documents: list[Document]) -> list[str]:
    problems = [f"kind {d['kind']} is not allowed" for d in documents if d["kind"] not in KINDS]
    for document in documents:
        name, spec = document["metadata"]["name"], document.get("spec", {})
        if document["kind"] == "ConfigMap":
            problems += [f"{name}: secret in a ConfigMap ({key})" for key, value in document["data"].items()
                         if looks_secret(key, value)]  # fmt: skip
        if document["kind"] == "Service" and spec.get("type", "ClusterIP") != "ClusterIP":
            if name != "frontend" or spec["type"] != "NodePort" or spec.get("externalTrafficPolicy") != "Local":
                problems.append(f"{name}: Service is open to the outside")
    return problems


def missing_workloads(documents: list[Document]) -> list[str]:
    return [f"{name}: the charts have no such workload" for name in USERS if name not in workloads(documents)]


def release_problems(documents: list[Document]) -> list[str]:
    """Rules of single workloads: replicas, updates, media volume, migration and connections."""
    found = workloads(documents)
    if missing := missing_workloads(documents):
        return missing  # the rules below compare workloads with each other
    problems = [f"{name}: more or fewer than one replica" for name, d in found.items()
                if d["kind"] != "Job" and d["spec"].get("replicas") != 1]  # fmt: skip
    if found["worker"]["spec"].get("strategy") != {"type": "Recreate"}:
        problems.append("worker: could run twice during an update")
    for name, workload in found.items():
        pod = workload["spec"]["template"]["spec"]
        claims = {v["name"]: v["persistentVolumeClaim"] for v in pod.get("volumes", []) if "persistentVolumeClaim" in v}
        if any(claim != {"claimName": MEDIA_CLAIM} for claim in claims.values()):
            problems.append(f"{name}: uses another volume than `{MEDIA_CLAIM}`")
        mounts = {(m["mountPath"], m.get("readOnly", False)) for c in pod["containers"]
                  for m in c.get("volumeMounts", []) if m["name"] in claims}  # fmt: skip
        if mounts != {"worker": {("/var/media", False)}, "backend": {("/var/media", True)}}.get(name, set()):
            problems.append(f"{name}: wrong access to the media volume")
    if settings(found["frontend"]["spec"]["template"]["spec"]["containers"][0]).get("BACKEND_INTERNAL_URL") != BACKEND_URL:
        problems.append(f"frontend: BACKEND_INTERNAL_URL is not {BACKEND_URL}")
    hooks = found["migrate"]["metadata"].get("annotations", {})
    if (hooks.get("helm.sh/hook"), hooks.get("helm.sh/hook-delete-policy")) != ("pre-install,pre-upgrade",
                                                                                "before-hook-creation"):  # fmt: skip
        problems.append("migrate: does not run before each install and upgrade")
    if not 0 < found["migrate"]["spec"].get("activeDeadlineSeconds", 0) <= 900:
        problems.append("migrate: does not end by itself")
    if (total := connections(documents)) > CONNECTION_LIMIT:
        problems.append(f"{total} database connections are possible, {CONNECTION_LIMIT} allowed")
    return problems


def connections(documents: list[Document]) -> int:
    """Most connections at one time: old and new pods of an update together, and a migration."""
    total = 1
    for name, readiness in (("backend", 1), ("worker", 0)):  # the readiness check may open its own connection
        spec = workloads(documents)[name]["spec"]
        surge = spec["strategy"].get("rollingUpdate", {}).get("maxSurge", 0 if spec["strategy"]["type"] == "Recreate" else 1)
        config = settings(spec["template"]["spec"]["containers"][0])
        per_process = int(config["DATABASE_POOL_SIZE"]) + int(config["DATABASE_MAX_OVERFLOW"]) + readiness
        total += per_process * (int(spec["replicas"]) + int(surge))
    return total


def problems(data: list[Document], app: list[Document]) -> list[str]:
    documents = data + app
    found = [text for name, workload in workloads(documents).items() for text in pod_problems(name, workload)]
    return found + object_problems(documents) + release_problems(documents)
