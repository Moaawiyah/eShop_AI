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
from collections.abc import Callable, Iterable
from typing import Any

import watchdog_account

NAMESPACE = "eshop"
MONITORING = "monitoring"
NAMESPACES = (NAMESPACE, "eshop-proofs", MONITORING)  # the second is the throwaway one of `cluster.sh proofs`
GRAFANA = "grafana-secrets"  # its database is new with every pod, so the Secret alone decides about the password
# Secret -> variable of the workload -> the value behind it. Workloads that share a value share its name here.
HOLDERS: dict[str, dict[str, str]] = {
    "postgres-secrets": {"POSTGRES_PASSWORD": "superuser", "POSTGRES_APP_PASSWORD": "application role",
                         "POSTGRES_MIGRATION_PASSWORD": "migration role", "WATCHDOG_POSTGRES_PASSWORD": "watchdog role"},
    "redis-secrets": {"REDIS_PASSWORD": "redis", "WATCHDOG_REDIS_PASSWORD": "watchdog redis"},
    "watchdog-secrets": {"WATCHDOG_POSTGRES_PASSWORD": "watchdog role", "WATCHDOG_REDIS_PASSWORD": "watchdog redis"},
    "migrate-secrets": {"POSTGRES_MIGRATION_PASSWORD": "migration role"},
    "worker-secrets": {"POSTGRES_PASSWORD": "application role", "REDIS_PASSWORD": "redis",
                       "LOG_PSEUDONYM_KEY": "log pseudonyms", "NOTIFICATION_ENCRYPTION_KEY": "notification sealing"},
    "backend-secrets": {"POSTGRES_PASSWORD": "application role", "REDIS_PASSWORD": "redis",
                        "LOG_PSEUDONYM_KEY": "log pseudonyms", "NOTIFICATION_ENCRYPTION_KEY": "notification sealing",
                        "MFA_ENCRYPTION_KEY": "mfa sealing", "AI_KEY_SALT": "assistant keys"},
}  # fmt: skip
ROLES = {"superuser": "postgres", "application role": "eshop_app", "migration role": "eshop_migrator",
         "watchdog role": "eshop_watchdog"}  # fmt: skip
SEALING = ("notification sealing", "mfa sealing")  # lists of keys: the first seals, all of them open
GROUPS = {"postgres": tuple(ROLES), "redis": ("redis", "watchdog redis"), "keys": ("log pseudonyms", "assistant keys", *SEALING)}
GROUPS["all"] = tuple(name for names in GROUPS.values() for name in names)
RESTART = {"postgres": ("worker", "backend", "watchdog"), "redis": ("redis", "worker", "backend", "watchdog"),
           "keys": ("worker", "backend"), "all": ("redis", "worker", "backend", "watchdog")}  # fmt: skip
MARK = "eshop.local/unfinished-rotation"  # label of a ConfigMap that exists while a group is being rotated
LAST = "backend-secrets"  # with new sealing keys: only after the worker, which opens what the backend seals
Values = dict[str, str]


class Refused(Exception):
    """Nothing was changed; the text is safe to show."""


def generate(name: str) -> str:
    if name in SEALING:
        return base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()  # a Fernet key
    return secrets.token_hex(24) if name in (*ROLES, *GROUPS["redis"]) else secrets.token_urlsafe(48)


class Cluster:
    def __init__(self, context: str, namespace: str = NAMESPACE) -> None:
        self.command = ["kubectl", f"--context={context}", f"--namespace={namespace}"]
        self.private: set[str] = set()  # every value seen, to keep it out of error messages

    def run(self, *args: str, stdin: str | None = None) -> str:
        result = subprocess.run([*self.command, *args], input=stdin, capture_output=True, text=True, check=False)
        if result.returncode != 0:
            message = result.stderr.strip()
            shown = {*self.private, *(base64.b64encode(value.encode()).decode() for value in self.private)}
            hidden = any(value in message for value in shown)  # before cutting: half a value would not be found
            raise RuntimeError(f"kubectl {args[0]}: " + ("(hidden)" if hidden else message[-400:]))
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

    def unfinished(self) -> list[str]:
        """Groups whose rotation was stopped. All Secrets may be new by then while a pod still uses the old values."""
        found = json.loads(self.run("get", "configmaps", f"--selector={MARK}", "-o", "json"))["items"]
        return sorted(item["metadata"]["labels"][MARK] for item in found)

    def mark(self, group: str) -> None:
        metadata = {"name": f"unfinished-rotation-{group}", "labels": {MARK: group}}
        self.run("create", "-f", "-", stdin=json.dumps({"apiVersion": "v1", "kind": "ConfigMap", "metadata": metadata}))

    def unmark(self, groups: Iterable[str]) -> None:
        for group in groups:
            self.run("delete", "configmap", f"unfinished-rotation-{group}")

    def store(self, existing: dict[str, dict[str, Any]], values: Values, names: Iterable[str]) -> None:
        for name in names:
            keys = HOLDERS[name]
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

    def running(self, pod: str) -> bool:
        ready = 'jsonpath={.status.conditions[?(@.type=="Ready")].status}'
        return self.run("get", "pod", pod, "--ignore-not-found", "-o", ready).strip() == "True"

    def psql(self, command: tuple[str, ...], text: str) -> str:
        return self.run("exec", "-i", "postgres-0", "--", *command, stdin=text)

    def refuse_a_changed_watchdog(self) -> None:
        """Before anything changes: whoever gave the account more rights has to take them back."""
        if extra := self.psql(watchdog_account.AS_OWNER, watchdog_account.unexpected()).splitlines():
            shown = "; ".join(ascii(line[:120]) for line in extra[:5])  # names from the database
            raise Refused(f"the account {watchdog_account.ROLE} has more than it needs, so somebody changed it by hand: {shown}. "
                          "Take that back in PostgreSQL, then repeat this command")  # fmt: skip

    def set_watchdog_account(self, values: Values) -> None:
        """A database from before the Watchdog has none, and initdb never runs again."""
        self.psql(watchdog_account.SUPERUSER, watchdog_account.role(values["watchdog role"]))
        found = self.psql(watchdog_account.AS_OWNER, watchdog_account.rights())
        print(f"    {watchdog_account.ROLE}: account and rights are set")
        if watchdog_account.OPEN in found:
            print("    This volume is from before two restrictions for everyone; they are not changed here: docs/DEVELOPMENT.md, \"An older volume\"")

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
    unclear: list[str] = []
    for secret, keys in HOLDERS.items():
        for key, name in keys.items():
            value = existing.get(secret, {}).get("values", {}).get(key, "")
            if value and name in SEALING and name in replacing:  # after an interrupted rotation: lose no key
                values[name] = ",".join(dict.fromkeys([*filter(None, values.get(name, "").split(",")), *value.split(",")]))
            elif value and values.setdefault(name, value) != value and name not in replacing:
                unclear.append(name)
    if unclear:
        groups = {next(group for group, names in GROUPS.items() if name in names) for name in unclear}
        group = groups.pop() if len(groups) == 1 else "all"
        raise Refused(f"the Secrets disagree about: {', '.join(dict.fromkeys(unclear))}. Set new values: --rotate {group}")
    return values


def refuse_if_lost(values: Values, rotate: str | None) -> None:
    """What an existing database was made with cannot be invented again; that needs a decision."""
    # A new one is no loss for the Watchdog: its account is set again below, or for the first time.
    lost = [name for name in (*ROLES, *SEALING) if name not in values and name != "watchdog role"]
    groups = {group for group in ("postgres", "keys") if set(GROUPS[group]) & set(lost)}
    if groups <= {rotate} or rotate == "all":
        return
    group = groups.pop() if len(groups) == 1 else "all"
    effect = "" if group == "postgres" else ", which makes stored MFA secrets and unsent mail unreadable"
    raise Refused(f"the database exists, but these values are lost: {', '.join(lost)}. Set new ones{effect}: --rotate {group}")


def ensure(cluster: Cluster, rotate: str | None, generate: Callable[[str], str] = generate) -> None:
    existing = cluster.existing()
    replacing = GROUPS[rotate] if rotate else ()
    values = current(existing, replacing)
    database = cluster.has("persistentvolumeclaim", "data-postgres-0")
    if database:
        refuse_if_lost(values, rotate)
        if running := cluster.running("postgres-0"):
            cluster.refuse_a_changed_watchdog()
    unfinished = cluster.unfinished()
    if unfinished and not rotate:
        group = unfinished[0] if len(unfinished) == 1 else "all"
        raise Refused(f"a rotation stopped halfway ({', '.join(unfinished)}). Repeat it: --rotate {group}")
    if rotate and rotate not in unfinished:
        cluster.mark(rotate)
        unfinished.append(rotate)
    for name in {name for keys in HOLDERS.values() for name in keys.values()}:
        if name in replacing or name not in values:
            old = values.get(name, "")
            values[name] = generate(name) + (f",{old}" if old and name in SEALING else "")
    cluster.private |= set(values.values())
    if database and running:
        cluster.set_watchdog_account(values)
    elif database:
        print(f"    {watchdog_account.ROLE}: not checked, the database does not run. Afterwards: scripts/cluster.sh argocd verify")
    if rotate in ("postgres", "all") and database:
        cluster.set_role_passwords(values)
    staged = rotate in ("keys", "all")
    cluster.store(existing, values, [name for name in HOLDERS if not (staged and name == LAST)])
    for workload in RESTART[rotate] if rotate else ():
        if staged and workload == "backend":
            cluster.store(existing, values, [LAST])
        if cluster.has("deployment", workload):
            cluster.run("rollout", "restart", f"deployment/{workload}")
            cluster.run("rollout", "status", f"deployment/{workload}", "--timeout=180s")
            print(f"    {workload}: restarted")
    if rotate:
        done = [group for group in unfinished if rotate in (group, "all")]
        cluster.unmark(done)
        if left := [group for group in unfinished if group not in done]:
            print(f"    still unfinished: --rotate {left[0] if len(left) == 1 else 'all'}")


def ensure_grafana(cluster: Cluster) -> None:
    """The password of the monitoring pages (SHOP-089). A new one: delete the Secret, then `monitoring up`."""
    if cluster.has("secret", GRAFANA):
        print(f"    {GRAFANA}: unchanged")
        return
    data = {key: secrets.token_urlsafe(36) for key in ("GF_SECURITY_ADMIN_PASSWORD", "GF_SECURITY_SECRET_KEY")}
    cluster.private |= set(data.values())
    manifest = {"apiVersion": "v1", "kind": "Secret", "type": "Opaque", "metadata": {"name": GRAFANA}, "stringData": data}
    cluster.run("create", "-f", "-", stdin=json.dumps(manifest))
    print(f"    {GRAFANA}: created ({', '.join(data)})")


def main() -> int:
    parser = argparse.ArgumentParser(prog="cluster.sh secrets", description="Create missing Secrets; keep existing values.")
    parser.add_argument("--context", required=True, help=argparse.SUPPRESS)
    parser.add_argument("--namespace", choices=NAMESPACES, default=NAMESPACE, help=argparse.SUPPRESS)
    parser.add_argument("--rotate", choices=sorted(GROUPS), help="set new values for this group and restart its users")
    options = parser.parse_args()
    if not re.fullmatch(r"kind-eshop(-[a-z0-9]+)?", options.context):
        parser.error("only for the local cluster of this project")
    if options.namespace == MONITORING and options.rotate:
        parser.error("--rotate is for the application")
    try:
        cluster = Cluster(options.context, options.namespace)
        if options.namespace == MONITORING:
            ensure_grafana(cluster)
        else:
            ensure(cluster, options.rotate)
    except Refused as error:
        print(f"cluster.sh: {error}. Nothing changed.", file=sys.stderr)
        return 1
    except RuntimeError as error:
        print(f"cluster.sh: {error}\nStopped halfway; the same command can be repeated.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
