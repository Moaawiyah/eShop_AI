#!/usr/bin/env python3
"""Secrets of the application in the local cluster (SHOP-092, ADR-0027). Run by `scripts/cluster.sh secrets`.

Random local values, one Secret per workload with only what it needs; the frontend and Mailpit get none. A value
lives in the memory of this process and in the cluster. It goes to kubectl through standard input: never into an
argument, a file, the output or an annotation (so `create` and `replace`, not `apply`). Existing values are kept;
only `--rotate` changes them. Kubernetes stores them unencrypted in the node: for throwaway values only.
"""

from __future__ import annotations

import argparse
import base64
import json
import re
import secrets
import subprocess
import sys
from collections.abc import Callable
from typing import Any

NAMESPACE = "eshop"
# Secret -> variable of the workload -> the value behind it. Workloads that share a value share its name here.
HOLDERS: dict[str, dict[str, str]] = {
    "postgres-secrets": {"POSTGRES_PASSWORD": "superuser", "POSTGRES_APP_PASSWORD": "application role",
                         "POSTGRES_MIGRATION_PASSWORD": "migration role"},
    "redis-secrets": {"REDIS_PASSWORD": "redis"},
    "migrate-secrets": {"POSTGRES_MIGRATION_PASSWORD": "migration role"},
    "backend-secrets": {"POSTGRES_PASSWORD": "application role", "REDIS_PASSWORD": "redis",
                        "LOG_PSEUDONYM_KEY": "log pseudonyms", "NOTIFICATION_ENCRYPTION_KEY": "notification sealing",
                        "MFA_ENCRYPTION_KEY": "mfa sealing", "AI_KEY_SALT": "assistant keys"},
    "worker-secrets": {"POSTGRES_PASSWORD": "application role", "REDIS_PASSWORD": "redis",
                       "LOG_PSEUDONYM_KEY": "log pseudonyms", "NOTIFICATION_ENCRYPTION_KEY": "notification sealing"},
}  # fmt: skip
ROLES = {"superuser": "postgres", "application role": "eshop_app", "migration role": "eshop_migrator"}
SEALING = ("notification sealing", "mfa sealing")  # lists of keys: the first seals, all of them open
GROUPS = {"postgres": tuple(ROLES), "redis": ("redis",), "keys": ("log pseudonyms", "assistant keys", *SEALING)}
RESTART = {"postgres": ("backend", "worker"), "redis": ("redis", "backend", "worker"), "keys": ("backend", "worker")}
Values = dict[str, str]


class Refused(Exception):
    """Nothing was changed; the text is safe to show."""


def generate(name: str) -> str:
    if name in SEALING:
        return base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()  # a Fernet key
    return secrets.token_hex(24) if name in (*ROLES, "redis") else secrets.token_urlsafe(48)


class Cluster:
    def __init__(self, context: str) -> None:
        self.command = ["kubectl", f"--context={context}", f"--namespace={NAMESPACE}"]
        self.private: set[str] = set()  # every value seen, to keep it out of error messages

    def run(self, *args: str, stdin: str | None = None) -> str:
        result = subprocess.run([*self.command, *args], input=stdin, capture_output=True, text=True, check=False)
        if result.returncode != 0:
            message = result.stderr.strip()[-400:]
            shown = {*self.private, *(base64.b64encode(value.encode()).decode() for value in self.private)}
            raise RuntimeError(f"kubectl {args[0]}: " + ("(hidden)" if any(v in message for v in shown) else message))
        return result.stdout

    def existing(self) -> dict[str, dict[str, Any]]:
        found = {item["metadata"]["name"]: item for item in json.loads(self.run("get", "secrets", "-o", "json"))["items"]}
        wanted = {name: found[name] for name in HOLDERS if name in found}
        for item in wanted.values():
            item["values"] = {key: base64.b64decode(value).decode() for key, value in item.get("data", {}).items()}
            self.private |= {value for value in item["values"].values() if value}
        return wanted

    def has(self, kind: str, name: str) -> bool:
        return bool(self.run("get", kind, name, "--ignore-not-found", "-o", "name").strip())

    def store(self, existing: dict[str, dict[str, Any]], values: Values) -> None:
        for name, keys in HOLDERS.items():
            data = {key: values[value] for key, value in keys.items()}
            if name in existing and existing[name]["values"] == data:
                print(f"    {name}: unchanged")
                continue
            metadata: dict[str, Any] = {"name": name, "labels": {"app.kubernetes.io/part-of": NAMESPACE}}
            if name in existing:  # fails if somebody else changed it meanwhile
                metadata["resourceVersion"] = existing[name]["metadata"]["resourceVersion"]
            manifest = {"apiVersion": "v1", "kind": "Secret", "type": "Opaque", "metadata": metadata, "stringData": data}
            self.run("replace" if name in existing else "create", "-f", "-", stdin=json.dumps(manifest))
            print(f"    {name}: {'updated' if name in existing else 'created'} ({', '.join(keys)})")

    def set_role_passwords(self, values: Values) -> None:
        """Through the socket inside the pod, where the server asks for no password. The first line keeps the
        statements out of the server log, also when one of them fails."""
        lines = ["SET log_statement = 'none'; SET log_min_error_statement = 'panic'; SET log_min_duration_statement = -1;"]
        for name, role in ROLES.items():
            if not re.fullmatch(r"[0-9a-f]{48}", values[name]):
                raise ValueError("unexpected password format")
            lines.append(f"ALTER ROLE {role} PASSWORD '{values[name]}';")
        self.run("exec", "-i", "postgres-0", "--", "psql", "--no-psqlrc", "--quiet", "--single-transaction",
                 "--set=ON_ERROR_STOP=1", "--username=postgres", "--dbname=postgres", "--file=-",
                 stdin="\n".join(lines) + "\n")  # fmt: skip


def current(existing: dict[str, dict[str, Any]], replacing: tuple[str, ...]) -> Values:
    """The value behind each name, from whichever Secret still holds it. Names in `replacing` may be unclear."""
    values: Values = {}
    for secret, keys in HOLDERS.items():
        for key, name in keys.items():
            value = existing.get(secret, {}).get("values", {}).get(key, "")
            if value and values.setdefault(name, value) != value and name not in replacing:
                group = next(group for group, names in GROUPS.items() if name in names)
                raise Refused(f"the Secrets disagree about '{name}' (see {secret}). Set a new one: --rotate {group}")
    return values


def ensure(cluster: Cluster, rotate: str | None, generate: Callable[[str], str] = generate) -> None:
    existing = cluster.existing()
    replacing = GROUPS[rotate] if rotate else ()
    values = current(existing, replacing)
    database = cluster.has("persistentvolumeclaim", "data-postgres-0")
    if database and rotate != "postgres" and not ROLES.keys() <= values.keys():
        raise Refused("a password of the existing database is lost. Set new ones: --rotate postgres")
    for name in {name for keys in HOLDERS.values() for name in keys.values()}:
        if name in replacing or name not in values:
            old = values.get(name, "")
            values[name] = generate(name) + (f",{old}" if old and name in SEALING else "")
    cluster.private |= set(values.values())
    if rotate == "postgres" and database:
        cluster.set_role_passwords(values)
    cluster.store(existing, values)
    for workload in RESTART[rotate] if rotate else ():
        if cluster.has("deployment", workload):
            cluster.run("rollout", "restart", f"deployment/{workload}")
            cluster.run("rollout", "status", f"deployment/{workload}", "--timeout=180s")
            print(f"    {workload}: restarted")


def main() -> int:
    parser = argparse.ArgumentParser(prog="cluster.sh secrets", description="Create missing Secrets; keep existing values.")
    parser.add_argument("--context", required=True, help=argparse.SUPPRESS)
    parser.add_argument("--rotate", choices=sorted(GROUPS), help="set new values for this group and restart its users")
    options = parser.parse_args()
    if not re.fullmatch(r"kind-eshop(-[a-z0-9]+)?", options.context):
        parser.error("only for the local cluster of this project")
    try:
        ensure(Cluster(options.context), options.rotate)
    except Refused as error:
        print(f"cluster.sh: {error}. Nothing changed.", file=sys.stderr)
        return 1
    except RuntimeError as error:
        print(f"cluster.sh: {error}\nStopped halfway; the same command can be repeated.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
