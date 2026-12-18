#!/usr/bin/env python3
"""Production-stack hardening check (SHOP-078, FR-DEV, NFR-SEC). Standard library only.

Run after `docker compose up --wait`, before Playwright. The stack is selected like everywhere else
in the e2e suite, through the standard Compose variables (COMPOSE_PROJECT_NAME, COMPOSE_FILE,
COMPOSE_ENV_FILES) or the current directory. Facts come from `docker compose ps` and `docker inspect`.

Secret safety: environment variables are checked by NAME and emptiness only; no value is printed.
Exit status 0 when every check passes, 1 otherwise (all failures are listed).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import urllib.request

HARDENED = ("backend", "worker", "migrate", "frontend")
# Credentials the application containers must not hold (SECURITY section 15, ADR-0006).
EMPTY_IN_APP = ("POSTGRES_MIGRATION_PASSWORD", "POSTGRES_SUPERUSER_PASSWORD", "MCP_POSTGRES_PASSWORD")
FORBIDDEN_IN_FRONTEND = ("POSTGRES", "REDIS", "DATABASE", "MFA_ENCRYPTION", "NOTIFICATION_ENCRYPTION")
HEADERS = {
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "referrer-policy": None,
    "permissions-policy": None,
    "cross-origin-opener-policy": "same-origin",
}

failures: list[str] = []


def check(ok: bool, message: str) -> None:
    print(f"{'ok  ' if ok else 'FAIL'} {message}")
    if not ok:
        failures.append(message)


def docker(*args: str, timeout: int = 60) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["docker", *args], capture_output=True, text=True, timeout=timeout, check=False)


def compose_ps() -> list[dict]:
    done = docker("compose", "ps", "-a", "--format", "json")
    if done.returncode != 0:
        sys.exit(f"docker compose ps failed: {done.stderr.strip()[-300:]}")
    text = done.stdout.strip()
    if text.startswith("["):
        return json.loads(text)
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def inspect(container: str) -> dict:
    done = docker("inspect", container)
    if done.returncode != 0:
        sys.exit(f"docker inspect {container} failed")
    return json.loads(done.stdout)[0]


def env_of(info: dict) -> dict[str, str]:
    pairs = (item.partition("=") for item in info["Config"].get("Env") or [])
    return {name: value for name, _, value in pairs}


def check_state(rows: list[dict]) -> dict[str, dict]:
    by_service = {row["Service"]: row for row in rows}
    for service, row in sorted(by_service.items()):
        if service == "migrate":
            check(row["State"] == "exited" and row.get("ExitCode") == 0, "migrate exited with code 0")
        else:
            healthy = row["State"] == "running" and row.get("Health") == "healthy"
            check(healthy, f"{service} is running and healthy")
    for required in HARDENED:
        check(required in by_service, f"service {required} exists")
    return by_service


def check_hardening(service: str, info: dict) -> None:
    host = info["HostConfig"]
    user = info["Config"].get("User") or ""
    check(user not in ("", "0", "root") and not user.startswith("0:"), f"{service} is configured to run as a non-root user")
    check(bool(host.get("ReadonlyRootfs")), f"{service} has a read-only root filesystem")
    check("ALL" in (host.get("CapDrop") or []), f"{service} drops ALL capabilities")
    check(not host.get("CapAdd"), f"{service} adds no capabilities")
    check(any(o.startswith("no-new-privileges") for o in host.get("SecurityOpt") or []), f"{service} sets no-new-privileges")
    check(not host.get("Privileged"), f"{service} is not privileged")


def check_runtime(service: str, info: dict) -> None:
    """Effective user and a refused write to `/` inside a running service."""
    if info["State"]["Status"] != "running":
        return
    probes = {
        "backend": ["python", "-c", "import os,sys\nprint(os.getuid())\nopen('/probe','w')"],
        "worker": ["python", "-c", "import os,sys\nprint(os.getuid())\nopen('/probe','w')"],
        "frontend": ["node", "-e", "console.log(process.getuid());require('fs').writeFileSync('/probe','x')"],
    }
    if service not in probes:
        return
    done = docker("exec", info["Id"], *probes[service])
    uid = done.stdout.split()[0] if done.stdout.split() else ""
    check(uid.isdigit() and uid != "0", f"{service} runs with a non-root uid (effective uid is not 0)")
    check(done.returncode != 0, f"a write to / fails inside {service}")


def check_ports(rows: list[dict]) -> None:
    for row in rows:
        ports = (inspect(row["ID"])["NetworkSettings"].get("Ports") or {})
        for container_port, bindings in ports.items():
            for binding in bindings or []:
                check(binding["HostIp"] == "127.0.0.1", f"{row['Service']} publishes {container_port} on 127.0.0.1 only")


def check_environment(service: str, info: dict) -> None:
    env = env_of(info)
    if service in ("backend", "worker"):
        for name in EMPTY_IN_APP:
            check(env.get(name, "") == "", f"{service} has an empty {name}")
    if service == "frontend":
        leaked = sorted(n for n in env if any(n.startswith(prefix) for prefix in FORBIDDEN_IN_FRONTEND))
        check(not leaked, f"frontend holds no database, Redis or encryption variables (found names: {leaked})")


def check_worker_heartbeat(info: dict) -> None:
    """The container's own healthcheck command, pointed at a stale and a fresh heartbeat file in /tmp."""
    test = info["Config"]["Healthcheck"]["Test"]
    command = test[1:]  # drop CMD
    stale = "/tmp/e2e-stale-heartbeat"
    prep = docker("exec", info["Id"], "python", "-c", f"import os;open('{stale}','w').close();os.utime('{stale}',(1,1))")
    check(prep.returncode == 0, "worker: stale heartbeat file prepared in tmpfs")
    stale_run = docker("exec", "-e", f"WORKER_HEARTBEAT_FILE={stale}", info["Id"], *command)
    check(stale_run.returncode == 1, "worker healthcheck fails for a stale heartbeat")
    missing = docker("exec", "-e", "WORKER_HEARTBEAT_FILE=/tmp/e2e-no-such-heartbeat", info["Id"], *command)
    check(missing.returncode == 1, "worker healthcheck fails for a missing heartbeat")
    docker("exec", info["Id"], "python", "-c", f"import os;os.remove('{stale}')")
    fresh = docker("exec", info["Id"], *command)
    check(fresh.returncode == 0, "worker healthcheck passes with the real, fresh heartbeat")


def check_headers() -> None:
    url = os.environ.get("BASE_URL", "http://127.0.0.1:3000")
    with urllib.request.urlopen(url, timeout=20) as response:  # noqa: S310 - loopback test stack
        headers = {k.lower(): v for k, v in response.headers.items()}
    for name, expected in HEADERS.items():
        value = headers.get(name)
        check(value is not None and (expected is None or value == expected), f"frontend sends {name}")
    check("x-powered-by" not in headers, "frontend does not send x-powered-by")


def main() -> int:
    rows = compose_ps()
    by_service = check_state(rows)
    for service in HARDENED:
        row = by_service.get(service)
        if row is None:
            continue
        info = inspect(row["ID"])
        check_hardening(service, info)
        check_environment(service, info)
        check_runtime(service, info)
        if service == "worker":
            check_worker_heartbeat(info)
    check_ports(rows)
    check_headers()
    print(f"\n{len(failures)} failure(s)" if failures else "\nstack checks passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
