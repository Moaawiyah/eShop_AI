"""Mistakes that somebody could make in monitoring/prometheus/alerts.yml: the alert, what is wrong, the right text, the wrong
one. test_alerts.py makes each of them, and at least one case about that alert has to notice it."""

from __future__ import annotations

WAITING = 'reason=~"CrashLoopBackOff|ErrImage.*|ImagePullBackOff|InvalidImageName|CreateContainer.*Error|RunContainerError"'
SLOW = {"catalog": 'route=~"/api/v1/(products|search|categories)"}', "product": 'route="/api/v1/products/{slug}"}',
        "checkout": 'route=~"/api/v1/(cart|orders)(/.*)?"}', "assistant": "eshop_assistant_turn_duration_seconds_count"}  # fmt: skip
SOURCES = ("database", "budgets", "dependencies", "requests", "pool", "worker_pool", "assistant", "jobs", "imports", "kubernetes_pods",
           "kubernetes_deployments", "kubernetes_statefulsets")  # fmt: skip
KEEPS = ("DependencyDown", "WorkloadUnavailable", "PodRestarting", "WatchdogFinding", "WorkerStale", "DatabaseConnectionsHigh", "ScheduleOverdue",
         "DeadLettersGrowing")  # fmt: skip
CASES: list[tuple[str, str, str, str]] = [
    ("HighErrorRate", "probes count as requests", '{route!~"/health/.*"}[5m]', "[5m]"),
    ("HighErrorRate", "a first burst is not seen", "and on (job) (up{job=\"api\"} offset 5m)", "and on (job) (up{job=\"nobody\"} offset 5m)"),
    ("TargetDown", "a target that is gone", 'or absent(up{job="api"}) == 1', ""),
    ("WorkerStale", "missing numbers look healthy", 'unless on () max(eshop_sample_ok{source="database"}) == 1', "and on () vector(0) == 1"),
    ("WatchdogStale", "a missing Watchdog looks healthy", "or absent(eshop_watchdog_last_round_timestamp_seconds) == 1", ""),
    ("TargetDown", "a stopped worker looks like one that never started", "unless on () eshop_worker_last_beat_age_seconds", ""),
    ("DeadLettersGrowing", "a retry hides a new dead letter", "eshop_jobs_dead_lettered_last_hour", "eshop_jobs_dead_letters"),
    ("ImportFailed", "only the counter of the import", 'eshop_jobs_finished_total{job_type="import_products"', 'eshop_jobs_finished_total{job_type="other"'),
    ("DatabasePoolSaturated", "one idle process hides a full one", "max by (job) (eshop_db_pool", "min by (job) (eshop_db_pool"),
    ("DatabasePoolSaturated", "only a completely full pool counts", "eshop_db_pool_limit) > 0.9", "eshop_db_pool_limit) > 0.99"),
    *(("HighLatency", f"a slow {area} needs many visitors", f"{selector}[5m])) >= 20", f"{selector}[5m])) >= 200")
      for area, selector in SLOW.items()),
    ("AiProviderErrors", "the provider may fail 29 times", '{outcome!~"ok|cancelled"}[5m])) >= 3', '{outcome!~"ok|cancelled"}[5m])) >= 30'),
    *(("PodRestarting", f"{reason} is not seen", listed, listed.replace(part, "x")) for listed in [WAITING] for reason, part in (
        ("CrashLoopBackOff", "CrashLoopBackOff"), ("ErrImagePull", "ErrImage.*"), ("ImagePullBackOff", "ImagePullBackOff"),
        ("InvalidImageName", "InvalidImageName"), ("CreateContainerConfigError", "CreateContainer.*Error"), ("RunContainerError", "RunContainerError"))),
    ("PodRestarting", "CreateContainerConfigError is forgotten", "CreateContainer.*Error", "CreateContainerError"),
    ("PodRestarting", "CreateContainerError is forgotten", "CreateContainer.*Error", "CreateContainerConfigError"),
    ("WatchdogFinding", "a budget that is nearly used up", 'component=~"queue|jobs|gatekeeper", state', 'component=~"queue|jobs", state'),
    ("WatchdogFinding", "jobs that fail again and again", 'component=~"queue|jobs|gatekeeper", state', 'component=~"queue|gatekeeper", state'),
    ("ImportFailed", "a failed import is forgotten after a minute", 'eshop_imports_total{outcome="failed"}[15m]', 'eshop_imports_total{outcome="failed"}[1m]'),
    ("ImportFailed", "a failed import job is forgotten after a minute", 'outcome="failed"}[15m])) > 0\n        labels', 'outcome="failed"}[1m])) > 0\n        labels'),
    *(("WorkloadUnavailable", f"{name} may be missing", listed, listed.replace(name, "x")) for listed in ("backend|frontend|worker|redis", "watchdog|mailpit")
      for name in listed.split("|")),
    ("WorkloadUnavailable", "postgres may be missing", 'kube_statefulset_status_replicas_ready{statefulset="postgres"} <',
     'kube_statefulset_status_replicas_ready{statefulset="x"} <'),
    ("WorkloadUnavailable", "a workload that somebody set to 0", "clamp_min(kube_deployment_spec_replicas, 1)", "kube_deployment_spec_replicas"),
    ("WorkloadUnavailable", "one of two pods is enough", "< clamp_min(kube_deployment_spec_replicas, 1)", "< 1"),
    ("WorkloadUnavailable", "an update is an outage", "for: 3m\n        keep_firing_for: 5m", "for: 1m\n        keep_firing_for: 5m"),
    ("WorkloadUnavailable", "a deleted storefront", 'max(absent(kube_deployment_spec_replicas{deployment="frontend"})) == 1', "vector(0) == 1"),
    *(("MetricsSourceFailing", f"{name} without its numbers looks healthy", f'"source", "{name}", "", "")', f'"source", "{name}", "", "") > 1') for name in SOURCES),
    *((name, f"{name} ends when its numbers disappear", f'ALERTS{{alertname="{name}"', f'ALERTS{{alertname="x{name}"') for name in KEEPS),
]  # fmt: skip
