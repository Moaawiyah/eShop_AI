"""What every rendered object must fulfil (ADR-0027, risks K1, K4, K5, K7 and K8). Each function returns
its findings as text; an empty list means that the charts pass."""

from __future__ import annotations

import re
from typing import Any

from . import inventory
from .probes import probe_problems
from .render import Document, pins
from .settings import setting_problems

COMPONENT = inventory.COMPONENT
USERS = {"postgres": 999, "redis": 999, "mailpit": 1000, "backend": 10001, "worker": 10001, "migrate": 10001,
         "frontend": 1000, "watchdog": 10001}  # fmt: skip
SECRETS = {name: {f"{name}-secrets"} for name in ("postgres", "redis", "backend", "worker", "migrate", "watchdog")}
KINDS = {"ConfigMap", "Deployment", "Job", "NetworkPolicy", "PersistentVolumeClaim", "Service", "StatefulSet"}
COMMIT_IMAGE = re.compile(r"[a-z0-9./:-]+/(backend|frontend):([0-9a-f]{12}|[0-9a-f]{40})")
VERSION_IMAGE = re.compile(r"[a-z0-9./-]+/(postgres|redis|mailpit):v?\d+\.\d+[\w.-]*")
SECRET_NAME = re.compile(r"PASSWORD|SECRET|TOKEN|SALT|CREDENTIAL|_KEY$|^KEY$", re.I)
LOCKED = {"allowPrivilegeEscalation": False, "readOnlyRootFilesystem": True, "capabilities": {"drop": ["ALL"]}}
VOLUMES = {"emptyDir", "configMap", "persistentVolumeClaim"}
POD_SETTINGS = {"containers", "volumes", "securityContext", "enableServiceLinks", "automountServiceAccountToken",
                "terminationGracePeriodSeconds", "restartPolicy"}  # fmt: skip
REGISTRY = "eshop-local/"  # where scripts/cluster.sh loads our builds and the images pinned by digest
# What runs in the pod. Its image could do something else with the same rights (`sh -c`).
COMMANDS = {
    "worker": ["python", "-m", "app.worker"], "migrate": ["alembic", "upgrade", "head"],
    "redis": ["sh", "/opt/eshop/redis/start-redis.sh"], "watchdog": ["python", "-m", "app.watchdog"],
}  # fmt: skip
CONFIG_MAPS = {"postgres": {"postgres-init", "postgres-no-gosu"}, "redis": {"redis-start"}}
SHARED_FILES = {"postgres", "backend", "worker"}  # write to a volume, so it belongs to their group
LIFECYCLE = {"preStop": {"sleep": {"seconds": 5}}}  # of the backend and the frontend; a command here would be a hidden program
CLAIM = {"accessModes", "resources", "storageClassName"}  # not `volumeName` or `dataSource`: another volume or its content
CONTAINER = {"name", "image", "imagePullPolicy", "command", "securityContext", "env", "envFrom", "ports", "lifecycle", "resources",
             "volumeMounts", "startupProbe", "readinessProbe", "livenessProbe"}  # fmt: skip
CONNECTION_LIMIT = 80
WATCHDOG_CONNECTIONS = 2  # fixed in the process (app/watchdog/launch.py); its database role allows 3
MEDIA_CLAIM = "media"


def workloads(documents: list[Document]) -> dict[str, Document]:
    """Component -> its workload. Fails when two claim the same component: one would hide the other."""
    if double := inventory.duplicates(documents):
        raise ValueError("; ".join(double))
    return dict(inventory.pods(documents))


def approved_image(name: str, image: str) -> bool:
    if name in ("postgres", "redis", "mailpit"):
        return image == REGISTRY + pins()[f"{name.upper()}_IMAGE"].split("@")[0]
    build = "frontend" if name == "frontend" else "backend"
    return name in USERS and image.rpartition(":")[0] == f"{REGISTRY}{build}"


def pod_security(name: str) -> dict[str, Any]:
    user = USERS.get(name)
    group = {"fsGroup": user, "fsGroupChangePolicy": "OnRootMismatch"} if name in SHARED_FILES else {}
    return {"runAsNonRoot": True, "runAsUser": user, "runAsGroup": user, "seccompProfile": {"type": "RuntimeDefault"}, **group}


def pod_problems(name: str, workload: Document, *, tracing: bool = False) -> list[str]:
    pod = (inventory.pod_template(workload) or {})["spec"]
    security = pod.get("securityContext", {})
    checks = {
        "service links are on": pod.get("enableServiceLinks") is False,
        "gets a Kubernetes token": pod.get("automountServiceAccountToken") is False and "serviceAccountName" not in pod,
        "wrong or missing numeric user": security.get("runAsUser") == USERS.get(name, -1),
        "may run as root": security.get("runAsNonRoot") is True and security.get("runAsGroup") not in (None, 0),
        "other security settings of the pod": security == pod_security(name),
        "no RuntimeDefault seccomp": security.get("seccompProfile") == {"type": "RuntimeDefault"},
        "pod setting is not allowed": pod.keys() <= POD_SETTINGS,  # hostNetwork, shareProcessNamespace, ...
        "volume type not allowed": all(volume.keys() - {"name"} <= VOLUMES for volume in pod.get("volumes", [])),
        "reads another ConfigMap": all(v["configMap"].get("name") in CONFIG_MAPS.get(name, set())
                                       for v in pod.get("volumes", []) if "configMap" in v),
        "more or fewer than one container": [c.get("name") for c in pod["containers"]] == [name],
        "emptyDir without a size limit": all("sizeLimit" in v["emptyDir"] for v in pod.get("volumes", []) if "emptyDir" in v),
    }  # fmt: skip
    problems = [f"{name}: {text}" for text, passed in checks.items() if not passed]
    for container in pod["containers"] + pod.get("initContainers", []) + pod.get("ephemeralContainers", []):
        problems += container_problems(name, container, tracing=tracing) + probe_problems(name, container)
    return problems


def container_problems(name: str, container: dict[str, Any], *, tracing: bool = False) -> list[str]:
    resources = container.get("resources", {})
    image = container["image"]
    sources = container.get("envFrom", [])
    own = [{"secretRef": {"name": secret}} for secret in sorted(SECRETS.get(name, set()))]
    env = container.get("env", [])
    checks = {
        "container is not locked down": container.get("securityContext") == LOCKED,
        "image is not pinned to a commit or version": bool(COMMIT_IMAGE.fullmatch(image) or VERSION_IMAGE.fullmatch(image)),
        "image is not the approved one": approved_image(name, image),
        "container setting is not allowed": container.keys() <= CONTAINER,
        "runs another command": container.get("command") == COMMANDS.get(name),
        "setting exists twice": len({e["name"] for e in env}) == len(env),
        "command before the start or stop is not allowed": container.get("lifecycle")
        == (LIFECYCLE if name in ("backend", "frontend") else None),
        "image could be pulled": container.get("imagePullPolicy") == "Never",
        "requests or limits are missing": all({"cpu", "memory"} <= resources.get(k, {}).keys() for k in ("requests", "limits")),
        "debug mode is on": settings(container).get("APP_DEBUG", "false") == "false",
        "port of the host": not any("hostPort" in port for port in container.get("ports", [])),
        "holds other Secrets than its own": sources == own,  # nothing else: no ConfigMap, prefix or `optional`
        "takes single keys from a Secret or another object": all(entry.keys() <= {"name", "value"} for entry in env),
        "secret written into the manifest": not any(looks_secret(e["name"], e.get("value", "")) for e in env),
    }  # fmt: skip
    found = [f"{name}: {text}" for text, passed in checks.items() if not passed]
    return found + setting_problems(name, settings(container), tracing=tracing)


def settings(container: dict[str, Any]) -> dict[str, str]:
    return {entry["name"]: entry.get("value", "") for entry in container.get("env", [])}


def looks_secret(name: str, value: str) -> bool:
    return bool(value) and bool(SECRET_NAME.search(name) or re.search(r"://[^/\s]*:[^/\s]*@", value))


def object_problems(documents: list[Document]) -> list[str]:
    problems = [f"kind {d['kind']} is not allowed" for d in documents if d["kind"] not in KINDS]
    for document in documents:
        name, spec = document["metadata"]["name"], document.get("spec", {})
        claims = [spec] if document["kind"] == "PersistentVolumeClaim" else [c.get("spec", {}) for c in spec.get("volumeClaimTemplates", [])]
        if any(claim.keys() - CLAIM or claim.get("accessModes") != ["ReadWriteOnce"] for claim in claims):
            problems.append(f"{name}: takes another volume or its content")
        if document["kind"] == "ConfigMap":
            problems += [f"{name}: secret in a ConfigMap ({key})" for key, value in (document.get("data") or {}).items()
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
    problems += [f"{name}: could run twice during an update" for name in ("worker", "watchdog")
                 if found[name]["spec"].get("strategy") != {"type": "Recreate"}]  # fmt: skip
    for name, workload in found.items():
        pod = workload["spec"]["template"]["spec"]
        claims = {v["name"]: v["persistentVolumeClaim"] for v in pod.get("volumes", []) if "persistentVolumeClaim" in v}
        if any(claim != {"claimName": MEDIA_CLAIM} for claim in claims.values()):
            problems.append(f"{name}: uses another volume than `{MEDIA_CLAIM}`")
        mounts = {(m["mountPath"], m.get("readOnly", False)) for c in pod["containers"]
                  for m in c.get("volumeMounts", []) if m["name"] in claims}  # fmt: skip
        if mounts != {"worker": {("/var/media", False)}, "backend": {("/var/media", True)}}.get(name, set()):
            problems.append(f"{name}: wrong access to the media volume")
    builds = {found[name]["spec"]["template"]["spec"]["containers"][0]["image"].rpartition(":")[2]
              for name in ("backend", "worker", "migrate", "frontend", "watchdog")}  # fmt: skip
    if len(builds) != 1:
        problems.append("images are from different commits")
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
    total = 1 + WATCHDOG_CONNECTIONS
    for name, readiness in (("backend", 1), ("worker", 0)):  # the readiness check may open its own connection
        spec = workloads(documents)[name]["spec"]
        surge = spec["strategy"].get("rollingUpdate", {}).get("maxSurge", 0 if spec["strategy"]["type"] == "Recreate" else 1)
        config = settings(spec["template"]["spec"]["containers"][0])
        per_process = int(config["DATABASE_POOL_SIZE"]) + int(config["DATABASE_MAX_OVERFLOW"]) + readiness
        total += per_process * (int(spec["replicas"]) + int(surge))
    return total


def problems(data: list[Document], app: list[Document], annotations: inventory.Annotations | None = None, *, tracing: bool = False) -> list[str]:
    """Everything that differs, for the charts as the local cluster gets them, without or with traces."""
    documents = data + app
    found = inventory.differences("eshop-data", data, annotations) + inventory.differences("eshop-app", app, annotations)
    found += [text for name, workload in inventory.pods(documents) for text in pod_problems(name, workload, tracing=tracing)]
    found += object_problems(documents)
    # The last rules compare single workloads, which needs exactly one of each.
    return found + (inventory.duplicates(documents) or release_problems(documents))
