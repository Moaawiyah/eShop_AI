"""How Kubernetes finds out that a pod works, and how a pod stops. A liveness check that needs another service
turns its outage into endless restarts, so the exact question of every probe is fixed here."""

from __future__ import annotations

from typing import Any

PROBES = ("startupProbe", "readinessProbe", "livenessProbe")
ACTIONS = ("exec", "httpGet", "tcpSocket", "grpc")


def http(path: str, port: int) -> dict[str, Any]:
    return {"httpGet": {"path": path, "port": port}}


def run(*command: str) -> dict[str, Any]:
    return {"exec": {"command": list(command)}}


POSTGRES = run("pg_isready", "--host=127.0.0.1", "--port=5432", "--quiet")
ALIVE = run("python", "-m", "app.worker_health", "--live")  # both loops go round; needs no database
REDIS = run("sh", "-c", 'REDISCLI_AUTH="$REDIS_PASSWORD" redis-cli --user "$REDIS_USER" ping | grep -q PONG')
DRAIN_SECONDS = 6  # longer than an unused connection stays open: 4 s from the frontend to the backend, 5 s from a visitor
# How a pod stops: it serves on while the Service moves to the new one. The only commands allowed here.
DRAIN = {"preStop": run("sh", "-c", f"touch /tmp/draining && sleep {DRAIN_SECONDS}")}
STOP: dict[str, dict[str, Any]] = {"backend": DRAIN, "frontend": DRAIN}
EXPECTED: dict[str, tuple[dict[str, Any] | None, ...]] = {  # in the order of PROBES
    "postgres": (POSTGRES, POSTGRES, POSTGRES),
    "redis": (None, REDIS, {"tcpSocket": {"port": 6379}}),
    "mailpit": (None, http("/readyz", 8025), http("/livez", 8025)),
    # Needs the database once, to start. Later its only pod must stay in the Service: it answers an outage with 503.
    "backend": (http("/health/ready", 8000), http("/health/live", 8000), http("/health/live", 8000)),
    "worker": (ALIVE, run("python", "-m", "app.worker_health"), ALIVE),
    "frontend": (http("/api/v1/config/public-flags", 3000), http("/healthz", 3000), http("/healthz", 3000)),
    # It completes its rounds, whatever they find.
    "watchdog": (http("/health/live", 9466),) * 3,
    "migrate": (None, None, None),
}


def probe_problems(name: str, container: dict[str, Any]) -> list[str]:
    problems = []
    for probe, wanted in zip(PROBES, EXPECTED.get(name, (None, None, None)), strict=True):
        found = container.get(probe)
        if (found and {key: found[key] for key in ACTIONS if key in found}) != wanted:
            problems.append(f"{name}: {probe} is not the agreed one")
    if name in STOP and container.get("lifecycle") != STOP[name]:
        problems.append(f"{name}: stops before the Service has moved on")
    return problems
