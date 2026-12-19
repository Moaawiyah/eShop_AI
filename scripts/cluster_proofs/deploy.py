"""Installs the throwaway workloads of the proofs: Secrets, data services, migration, application."""

from __future__ import annotations

import base64
import secrets
import time
from pathlib import Path

from .core import MANIFESTS, NAMESPACE, OUTSIDE, REPO, Report, Target

DOCKER = REPO / "deployment" / "docker"
CONFIG_MAPS: dict[str, Path] = {
    "postgres-initdb": DOCKER / "postgres" / "initdb",
    "postgres-sql": DOCKER / "postgres" / "sql",
    "redis-start": DOCKER / "redis",
}


def fernet_key() -> str:
    return base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()


def secret_values() -> dict[str, dict[str, str]]:
    """New random values for every run, one Secret per component with only what it needs. They exist in
    this process and in the cluster, never in a file, an argument list or the output."""
    superuser, migrator, app, redis = (secrets.token_hex(24) for _ in range(4))
    pseudonym = secrets.token_hex(32)
    stores = {"POSTGRES_PASSWORD": app, "REDIS_PASSWORD": redis, "LOG_PSEUDONYM_KEY": pseudonym}
    return {
        "postgres-bootstrap": {
            "POSTGRES_USER": "postgres", "POSTGRES_PASSWORD": superuser, "POSTGRES_DB": "postgres",
            "POSTGRES_APP_DB": "eshop", "POSTGRES_APP_USER": "eshop_app", "POSTGRES_APP_PASSWORD": app,
            "POSTGRES_MIGRATION_USER": "eshop_migrator", "POSTGRES_MIGRATION_PASSWORD": migrator,
        },
        "redis-auth": {"REDIS_USER": "eshop_app", "REDIS_PASSWORD": redis},
        "migrate-secrets": {"POSTGRES_MIGRATION_PASSWORD": migrator},
        "worker-secrets": stores,
        "backend-secrets": {**stores, "MFA_ENCRYPTION_KEY": fernet_key(), "AI_KEY_SALT": secrets.token_hex(32)},
    }  # fmt: skip


def remove(target: Target) -> None:
    """Deletes only the two proof namespaces (and with them every object in them). The workloads go first:
    with running pods, Kubernetes looks at a namespace again only after their whole grace period."""
    for namespace in (NAMESPACE, OUTSIDE):
        target.kubectl("-n", namespace, "delete", "deployment,statefulset,job,pod", "--all", "--wait=true")
    target.kubectl("delete", "namespace", NAMESPACE, OUTSIDE, "--ignore-not-found", "--wait=true", timeout=300)


def rollout(target: Target, *workloads: str) -> None:
    for workload in workloads:
        target.kubectl("-n", NAMESPACE, "rollout", "status", workload, "--timeout=180s")


def install(target: Target, report: Report) -> dict[str, dict[str, str]]:
    """Returns the generated values, so the isolation proof can search for them."""
    started = time.monotonic()
    target.apply("namespaces.yaml")
    values = secret_values()
    for name, data in values.items():
        target.create({"apiVersion": "v1", "kind": "Secret", "type": "Opaque",
                       "metadata": {"name": name, "namespace": NAMESPACE}, "stringData": data})  # fmt: skip
    for name, folder in CONFIG_MAPS.items():
        files = {path.name: path.read_text(encoding="utf-8") for path in sorted(folder.iterdir()) if path.is_file()}
        target.create({"apiVersion": "v1", "kind": "ConfigMap",
                       "metadata": {"name": name, "namespace": NAMESPACE}, "data": files})  # fmt: skip
    target.apply("data.yaml")
    rollout(target, "statefulset/postgres", "deployment/redis")
    target.apply("app.yaml")
    target.apply("probes.yaml")
    target.kubectl("-n", NAMESPACE, "wait", "--for=condition=complete", "job/migrate", "--timeout=180s")
    # The application may have started before the schema existed; from here on it must be healthy.
    rollout(target, "deployment/backend", "deployment/worker", "deployment/frontend")
    for namespace in (NAMESPACE, OUTSIDE):
        target.kubectl("-n", namespace, "wait", "--for=condition=Ready", "pod", "--timeout=120s",
                       "--field-selector=status.phase!=Succeeded", "--all")  # fmt: skip
    target.kubectl("-n", NAMESPACE, "exec", "deployment/backend", "--", "python", "-m", "app.seed", "demo")
    report.measurements["install_seconds"] = round(time.monotonic() - started, 1)
    return values


def apply_policies(target: Target) -> None:
    target.kubectl("apply", "-f", str(MANIFESTS / "network-policies.yaml"))
