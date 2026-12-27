"""Which metrics and labels exist, and which ones a query uses (SHOP-089). The metrics of the application come from their
contract, backend/app/core/telemetry/catalog.py; those of other programs are listed here, only as far as they are used. A
query that names anything else would show an empty panel or an alert that never fires, so tests/monitoring refuses it."""

from __future__ import annotations

import importlib.util
import re
import sys
from collections.abc import Mapping
from typing import Any

from chart_checks.render import REPO

CATALOG = REPO / "backend" / "app" / "core" / "telemetry" / "catalog.py"
Labels = Mapping[str, frozenset[str] | None]  # None: any value
SCRAPED = {"job": None, "instance": None}
WORKLOAD = {"namespace": None, "pod": None, "container": None, "uid": None}
OTHERS: dict[str, Labels] = {
    "up": {},
    "process_resident_memory_bytes": {},
    "alertmanager_notifications_failed_total": {"integration": None, "reason": None},
    "prometheus_notifications_errors_total": {"alertmanager": None},
    "prometheus_notifications_alertmanagers_discovered": {},
    "prometheus_rule_evaluation_failures_total": {"rule_group": None},
    "ALERTS": {"alertname": None, "alertstate": frozenset({"firing", "pending"}), "severity": None, "schedule": None},
    "argocd_app_info": {"name": None, "sync_status": None, "health_status": None},
    "kube_deployment_spec_replicas": {"namespace": None, "deployment": None},
    "kube_deployment_status_replicas_available": {"namespace": None, "deployment": None},
    "kube_statefulset_replicas": {"namespace": None, "statefulset": None},
    "kube_statefulset_status_replicas_ready": {"namespace": None, "statefulset": None},
    "kube_pod_container_status_ready": WORKLOAD,
    "kube_pod_container_status_restarts_total": WORKLOAD,
    "kube_pod_container_status_waiting_reason": WORKLOAD | {"reason": None},
    "kube_pod_container_status_last_terminated_reason": WORKLOAD | {"reason": None},
    "kube_pod_container_resource_limits": WORKLOAD | {"resource": frozenset({"cpu", "memory"}), "unit": None, "node": None},
}
# JOIN SHOP-090: the Watchdog brings these into the contract. Used only until then; remove after that merge.
PENDING: dict[str, Labels] = {
    "eshop_watchdog_state": {
        "component": frozenset({"database", "redis", "api", "worker", "queue", "jobs", "dead_letters", "schedules", "gatekeeper"}),
        "state": frozenset({"ok", "degraded", "failed", "unknown"})},
    "eshop_watchdog_answer_seconds": {"dependency": frozenset({"database", "redis", "api"})},
    "eshop_watchdog_last_round_timestamp_seconds": {},
}  # fmt: skip

TEXT = r'"(?:[^"\\]|\\.)*"'
CLAUSE = re.compile(r"\b(by|without|on|ignoring|group_left|group_right)\s*\(([^)]*)\)")
SELECTOR = re.compile(rf"([a-zA-Z_:][\w:]*)\s*(\{{(?:[^}}\"]|{TEXT})*\}})?")
MATCHER = re.compile(rf"(\w+)\s*(=~|!~|!=|=)\s*({TEXT})")
WORDS = {"and", "or", "unless", "bool", "offset", "by", "on", "ignoring", "without", "group_left", "group_right"}


def catalog() -> Any:
    """The contract itself, without the packages of the backend: the file needs only the standard library."""
    spec = importlib.util.spec_from_file_location("eshop_telemetry_catalog", CATALOG)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look their module up
    spec.loader.exec_module(module)
    return module


def application() -> dict[str, Labels]:
    """Series -> labels, with the three series of a histogram."""
    module = catalog()
    found: dict[str, Labels] = {}
    groups = [getattr(module, name, ()) for name in ("API_METRICS", "WORKER_METRICS", "WATCHDOG_METRICS")]
    for metric in (metric for group in groups for metric in group):
        if metric.kind == "histogram":
            bounds = frozenset(str(float(b)) for b in metric.buckets) | {"+Inf"}
            found |= {f"{metric.name}_{part}": dict(metric.labels) for part in ("count", "sum")}
            found[f"{metric.name}_bucket"] = {**metric.labels, "le": bounds}
        else:
            found[metric.name] = dict(metric.labels)
    return found if hasattr(module, "WATCHDOG_METRICS") else found | PENDING


def used(query: str) -> tuple[dict[str, list[tuple[str, str, str]]], set[str]]:
    """Metric -> its matchers (label, operator, value), and the labels that the query groups or joins by."""
    grouped = {label.strip() for _, labels in CLAUSE.findall(query) for label in labels.split(",") if label.strip()}
    plain = re.sub(r"\[[^\]]*\]", " ", CLAUSE.sub(" ", query))
    metrics: dict[str, list[tuple[str, str, str]]] = {}
    outside = re.compile(rf"{TEXT}|{SELECTOR.pattern}")
    for match in outside.finditer(plain):
        name, selector = match.group(1), match.group(2) or ""
        follows = plain[match.end() :].lstrip()
        before = plain[: match.start()].rstrip()
        number = before[-1:].isdigit() and match.start() == len(before)  # the unit of `5m`
        if not name or name in WORDS or number or (not selector and follows.startswith("(")):
            continue
        metrics.setdefault(name, []).extend((label, operator, value[1:-1]) for label, operator, value in MATCHER.findall(selector))
    return metrics, grouped


def unknown_values(allowed: frozenset[str], operator: str, value: str) -> list[str]:
    if operator in ("=", "!="):
        return [] if value in allowed else [value]
    parts = value.split("|") if re.fullmatch(r"[\w|]+", value) else [value]
    return [part for part in parts if not any(re.fullmatch(part, known) for known in allowed)]


def problems(query: str, metrics: Mapping[str, Labels]) -> list[str]:
    """What a query uses that does not exist. `metrics`: all that may be used."""
    found, grouped = used(query)
    result = [f"unknown metric {name}" for name in found if name not in metrics]
    labels = set(SCRAPED)
    for name in found.keys() & metrics.keys():
        known: Labels = {**metrics[name], **SCRAPED}
        labels |= known.keys()
        for label, operator, value in found[name]:
            allowed = known.get(label)
            if label not in known:
                result.append(f"{name} has no label {label}")
            elif allowed is not None:
                result += [f"{name}: {label} is never {text}" for text in unknown_values(allowed, operator, value)]
    made = set(re.findall(r"label_replace\(.*?,\s*\"(\w+)\"", query, flags=re.S))
    return result + [f"nothing has the label {label}" for label in sorted(grouped - labels - made)]
