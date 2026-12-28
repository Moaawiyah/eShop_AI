"""The settings of Argo CD, compared as a whole (SHOP-087): every key of every ConfigMap, and how each program is started.
A further key could switch the sign-in off, add an account or give it a role."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from chart_checks.render import Document

SETTINGS: dict[str, dict[str, str]] = {
    "argocd-cm": {
        "admin.enabled": "true", "accounts.admin": "login", "users.anonymous.enabled": "false", "users.session.duration": "8h",
        "exec.enabled": "false", "statusbadge.enabled": "false",
        "helm.enable": "true", "kustomize.enable": "false", "jsonnet.enable": "false",
        "resource.inclusions": """- apiGroups: [""]
  kinds: [ConfigMap, Service, PersistentVolumeClaim, Pod]
- apiGroups: [apps]
  kinds: [Deployment, StatefulSet, ReplicaSet]
- apiGroups: [batch]
  kinds: [Job]
- apiGroups: [networking.k8s.io]
  kinds: [NetworkPolicy]
""",
    },
    "argocd-cmd-params-cm": {
        "controller.status.processors": "2", "controller.operation.processors": "2", "controller.kubectl.parallelism.limit": "2",
        "reposerver.parallelism.limit": "1", "reposerver.enable.git.submodule": "false",
        "controller.self.heal.backoff.cap.seconds": "20",
        "controller.log.format": "json", "reposerver.log.format": "json", "server.log.format": "json", "server.insecure": "true",
    },
    "argocd-rbac-cm": {"policy.default": ""},
    "argocd-gpg-keys-cm": {}, "argocd-ssh-known-hosts-cm": {}, "argocd-tls-certs-cm": {},
}  # fmt: skip
# What the official manifest of the pinned version brings beside that: noise reduction, excluded kinds, public host keys.
UPSTREAM = {
    "argocd-cm": "486a57af33a212e6a5400bccd637990346b849c62585159c997d554ea9ef34d0",
    "argocd-ssh-known-hosts-cm": "a01ecd030534de9ad43f93ec7612b577f5c48bcb5e0a0f59ecccb932a34745b4",
}
NOTHING = hashlib.sha256(b"{}").hexdigest()
PROGRAMS = {  # how each one starts: arguments, and the variables with a fixed value
    "argocd-application-controller": (["/usr/local/bin/argocd-application-controller"],
        {"GOMEMLIMIT": "320MiB", "ARGOCD_CONTROLLER_REPLICAS": "1", "KUBECACHEDIR": "/tmp/kubecache"}),
    "argocd-repo-server": (["/usr/local/bin/argocd-repo-server"], {"GOMEMLIMIT": "200MiB"} | dict.fromkeys(
        ("HELM_CACHE_HOME", "HELM_CONFIG_HOME", "HELM_DATA_HOME"), "/helm-working-dir")),
    "argocd-server": (["/usr/local/bin/argocd-server"], {"GOMEMLIMIT": "160MiB"}),
    "argocd-redis": (["--save", "", "--appendonly", "no", "--maxmemory", "40mb", "--maxmemory-policy", "allkeys-lru",
                      "--requirepass $(REDIS_PASSWORD)"], {}),
}  # fmt: skip
SOURCES = {"argocd-cm", "argocd-cmd-params-cm", "argocd-redis"}


def setting_problems(name: str, data: dict[str, str]) -> list[str]:
    if name not in SETTINGS:
        return [f"{name}: unknown settings"]
    wanted = SETTINGS[name]
    found = [f"{name}: {key} is not '{value.splitlines()[0] if value else ''}'" for key, value in wanted.items() if data.get(key) != value]
    rest = json.dumps({key: value for key, value in data.items() if key not in wanted}, sort_keys=True)
    if hashlib.sha256(rest.encode()).hexdigest() != UPSTREAM.get(name, NOTHING):
        found.append(f"{name}: settings that nobody agreed on")
    return found


def program_problems(name: str, pod: dict[str, Any]) -> list[str]:
    """An argument or a variable can overrule the settings."""
    [container] = pod["containers"]
    env = container.get("env", [])
    fixed = {item["name"]: item.get("value", "") for item in env if "valueFrom" not in item}
    sources = {source.get("name") for item in env for source in item.get("valueFrom", {}).values()}
    agreed = (container.get("args"), fixed) == PROGRAMS.get(name) and not container.get("command") and not container.get("envFrom")
    return [] if agreed and sources <= SOURCES else [f"{name}: starts with other arguments or variables"]


def settings_problems(documents: list[Document]) -> list[str]:
    found = {d["metadata"]["name"]: d.get("data", {}) for d in documents if d["kind"] == "ConfigMap"}
    problems = [f"{name}: missing" for name in SETTINGS if name not in found]
    problems += [f"{d['metadata']['name']}: unexpected content" for d in documents if d["kind"] == "ConfigMap" and "binaryData" in d]
    return problems + [text for name, data in found.items() for text in setting_problems(name, data)]
