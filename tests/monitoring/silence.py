"""Which alert silences which, written by hand and not read from the settings (test_mail.py compares both). An alert is
`Name label=value`. The rule: an alert is silent only while its own cause is reported."""

from __future__ import annotations

PODS = ("backend", "frontend", "worker", "postgres", "redis", "watchdog", "mailpit")
SOURCES = ("database", "budgets", "dependencies", "requests", "pool", "worker_pool", "assistant", "jobs", "imports", "kubernetes_pods")
ALERTS = [
    "DependencyDown dependency=database", "DependencyDown dependency=redis",
    "TargetDown job=api", "TargetDown job=worker", "TargetDown job=kube-state-metrics", "TargetDown job=alertmanager",
    "DatabasePoolSaturated job=api", "DatabasePoolSaturated job=worker", "DatabaseConnectionsHigh",
    "WorkerStale state=hung", "ScheduleOverdue schedule=session_cleanup", "WatchdogStale",
    "HighErrorRate", "HighLatency area=catalog", "HighLatency area=assistant", "AiProviderErrors provider=mock",
    "ImportFailed", "DeadLettersGrowing", "MigrationFailed", "MonitoringPipelineFailing",
    *(f"WatchdogFinding component={name}" for name in ("api", "queue", "jobs", "gatekeeper")),
    *(f"MetricsSourceFailing source={name}" for name in SOURCES),
    *(f"PodRestarting container={name}" for name in PODS), *(f"WorkloadUnavailable container={name}" for name in PODS),
]  # fmt: skip


def pods(*names: str) -> set[str]:
    return {f"{alert} container={name}" for alert in ("PodRestarting", "WorkloadUnavailable") for name in names}


SLOW = {"HighErrorRate", "HighLatency area=catalog", "HighLatency area=assistant"}
QUEUE, API = "WatchdogFinding component=queue", "WatchdogFinding component=api"
SCHEDULE = "ScheduleOverdue schedule=session_cleanup"
SILENCES: dict[str, set[str]] = {
    # The API and the worker are not ready without the database. The storefront is, and the Watchdog too.
    "DependencyDown dependency=database": {
        *SLOW, *pods("postgres", "backend", "worker"), "DatabasePoolSaturated job=api", "DatabasePoolSaturated job=worker", "DatabaseConnectionsHigh",
        "WorkerStale state=hung", SCHEDULE, "ImportFailed", "DeadLettersGrowing", "MigrationFailed", QUEUE, API, "WatchdogFinding component=jobs",
        "MetricsSourceFailing source=database"},
    # Sign-in and limits fail without Redis, and the budgets cannot be read. Queue, database and model do not need it.
    "DependencyDown dependency=redis": {*SLOW, *pods("redis"), "WatchdogFinding component=gatekeeper", "MetricsSourceFailing source=budgets"},
    "TargetDown job=api": {*SLOW, *pods("backend"), API},
    "TargetDown job=worker": {*pods("worker"), "WorkerStale state=hung", SCHEDULE, QUEUE},
    "TargetDown job=kube-state-metrics": set(), "TargetDown job=alertmanager": set(),
    "DatabasePoolSaturated job=api": SLOW,
    "DatabasePoolSaturated job=worker": set(),  # the API has a pool of its own
    "WorkerStale state=hung": {*pods("worker"), SCHEDULE, QUEUE},
    "WatchdogStale": pods("watchdog"),
    **{f"WorkloadUnavailable container={name}": {f"PodRestarting container={name}"} for name in PODS},
}  # fmt: skip


def labels(*alerts: str) -> list[dict[str, str]]:
    found = []
    for alert in alerts:
        name, *pairs = alert.split()
        found.append({"alertname": name, "severity": "warning", **dict(pair.split("=") for pair in pairs)})
        if "container" in found[-1]:
            found[-1]["namespace"] = "eshop"
    return found


def name(found: dict[str, str]) -> str:
    return " ".join([found["alertname"], *(f"{key}={value}" for key, value in found.items() if key not in ("alertname", "severity", "namespace"))])
