"""The telemetry contract: every metric, its labels and their values, every span attribute.

Dashboards and alerts (SHOP-089) depend on these names; a change here is a change of contract and
belongs in docs/ARCHITECTURE.md section 5.2 too. Longer than 150 lines because it is one table.

Rules (ADR-0028): no label or attribute for a user, email, address, product, search text, message
or ID of a business record. Each label has a closed set of values. `KNOWN` marks the sets that the
composition root supplies at start-up (routes, job types, tools, ...); any other value is reported
as `other`, so an unexpected value can neither leak nor create endless time series.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Final

OTHER = "other"
KNOWN: Final = None  # the values are known only at start-up
UNMATCHED_ROUTE = "unmatched"
HTTP_METHODS = frozenset({"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"})
STATUS_CLASSES = frozenset({"1xx", "2xx", "3xx", "4xx", "5xx"})


class Kind(StrEnum):
    COUNTER = "counter"
    GAUGE = "gauge"
    HISTOGRAM = "histogram"


@dataclass(frozen=True, slots=True, eq=False)  # compared by identity: there is one of each
class Metric:
    name: str
    kind: Kind
    help: str
    labels: Mapping[str, frozenset[str] | None] = field(default_factory=dict)
    buckets: tuple[float, ...] = ()
    grows: bool = False  # an age: it keeps growing between two samples


def _counter(name: str, text: str, **labels: frozenset[str] | None) -> Metric:
    return Metric(name, Kind.COUNTER, text, labels)


def _gauge(name: str, text: str, **labels: frozenset[str] | None) -> Metric:
    return Metric(name, Kind.GAUGE, text, labels)


def _values(*values: str) -> frozenset[str]:
    return frozenset(values)


# --- HTTP (API) -----------------------------------------------------------------------------
HTTP_REQUESTS = _counter(
    "eshop_http_requests_total",
    "Finished HTTP requests; errors are status_class 5xx (also responses cut off by an error).",
    method=HTTP_METHODS,
    route=KNOWN,
    status_class=STATUS_CLASSES,
)
HTTP_DURATION = Metric(
    "eshop_http_request_duration_seconds",
    Kind.HISTOGRAM,
    "Time from the first byte of the request to the end of the response.",
    {"method": HTTP_METHODS, "route": KNOWN},
    # NFR-PERF-001 to 003 and 007: 0.3 s, 0.2 s, 0.5 s and 1 s; 5 s: the database answer limit.
    (0.01, 0.025, 0.05, 0.1, 0.15, 0.2, 0.25, 0.3, 0.4, 0.5, 0.75, 1, 2.5, 5, 10, 30),
)
HTTP_IN_PROGRESS = _gauge("eshop_http_requests_in_progress", "HTTP requests being answered now.")

# --- Dependencies ---------------------------------------------------------------------------
DB_POOL_CONNECTIONS = _gauge(
    "eshop_db_pool_connections",
    "Connections of this process's database pool.",
    state=_values("in_use", "idle"),
)
DB_POOL_LIMIT = _gauge("eshop_db_pool_limit", "Most connections this process's pool may open.")
DB_SERVER_CONNECTIONS = _gauge(
    "eshop_db_server_connections", "Client connections of the whole PostgreSQL server."
)
DB_SERVER_LIMIT = _gauge(
    "eshop_db_server_connections_limit", "max_connections of the PostgreSQL server."
)
DEPENDENCY_UP = _gauge(
    "eshop_dependency_up",
    "1 when the API's last readiness check of the dependency succeeded, else 0.",
    dependency=_values("database", "redis"),
)
SAMPLE_OK = _gauge(
    "eshop_sample_ok",
    "1 when the last reading of the source worked; when 0, its metrics are absent.",
    source=_values("dependencies", "database", "budgets"),
)

# --- Jobs -----------------------------------------------------------------------------------
JOBS_QUEUE_DEPTH = _gauge(
    "eshop_jobs_queue_depth",
    "Jobs that are due, wait for a later time (retries included) or are running.",
    state=_values("due", "scheduled", "running"),
)
JOBS_DEAD_LETTERS = _gauge(
    "eshop_jobs_dead_letters", "Jobs that failed for good and were not discarded."
)
JOBS_NEW_DEAD_LETTERS = _gauge(
    "eshop_jobs_dead_lettered_last_hour",
    "Jobs that failed for good in the last hour; a retry or discard does not lower it.",
)
JOBS_RETRYING = _gauge(
    "eshop_jobs_retrying", "Queued jobs whose last execution failed (part of the queue depth)."
)
JOBS_OLDEST_DUE_AGE = _gauge(
    "eshop_jobs_oldest_due_age_seconds", "How long the oldest due job has waited; 0 without one."
)
WORKER_BEAT_AGE = Metric(
    "eshop_worker_last_beat_age_seconds",
    Kind.GAUGE,
    "Seconds since the newest sign of life of any worker; absent when there never was one.",
    grows=True,
)
WORKERS_ALIVE = _gauge(
    "eshop_workers_alive", "Workers with a fresh sign of life; also 0 when none ever started."
)
WORKERS_SILENT = _gauge(
    "eshop_workers_silent",
    "Workers without a fresh sign of life that neither stopped cleanly nor were replaced.",
)
SCHEDULE_OVERDUE = _gauge(
    "eshop_schedule_overdue",
    "1 when the schedule's current slot has not fired in time, else 0; absent before it is due.",
    schedule=KNOWN,
)
JOB_OUTCOMES = _values(
    "succeeded",
    "partially_succeeded",
    "retried",
    "failed",  # dead-lettered
    "released",  # given back at shutdown
    "lease_lost",  # another execution took over
    "unrecorded",  # the database did not take the result; the lease will expire
)
JOBS_FINISHED = _counter(
    "eshop_jobs_finished_total",
    "Ends of job executions; failed means dead-lettered, retried means it runs again.",
    job_type=KNOWN,
    outcome=JOB_OUTCOMES,
)
JOB_DURATION = Metric(
    "eshop_job_duration_seconds",
    Kind.HISTOGRAM,
    "Run time of one job execution.",
    {"job_type": KNOWN},
    (0.05, 0.25, 1, 5, 15, 60, 300, 900, 1800, 3600),
)

# --- Imports --------------------------------------------------------------------------------
IMPORTS_FINISHED = _counter(
    "eshop_imports_total",
    "Finished product imports.",
    outcome=_values("succeeded", "partially_succeeded", "failed"),
)
IMPORT_ROWS = _counter(
    "eshop_import_rows_total",
    "Rows of finished product imports.",
    result=_values("created", "updated", "skipped", "failed"),
)
IMPORT_RATE = Metric(
    "eshop_import_rows_per_second",
    Kind.HISTOGRAM,
    "Rows per second of one import of at least 100 rows (NFR-PERF-009 asks for 16.7).",
    buckets=(5, 10, 16.7, 25, 50, 100, 250, 500, 1000, 2500),
)

# --- Assistant and Gatekeeper ---------------------------------------------------------------
ASSISTANT_TURNS = _counter(
    "eshop_assistant_turns_total",
    "Assistant turns by outcome.",
    outcome=_values("ok", "refused", "no_match", "fallback", "cancelled", "error"),
)
ASSISTANT_DURATION = Metric(
    "eshop_assistant_turn_duration_seconds",
    Kind.HISTOGRAM,
    "Time of one assistant turn (NFR-PERF-007 asks for 1 s with the mock provider).",
    buckets=(0.05, 0.1, 0.25, 0.5, 0.75, 1, 2, 5, 10, 30, 60, 120),
)
ASSISTANT_FALLBACKS = _counter(
    "eshop_assistant_fallbacks_total",
    "Turns answered by keyword search instead of the model.",
    reason=_values(
        "ai_disabled",
        "provider_unavailable",
        "budget_exhausted",
        "timeout",
        "invalid_output",
        "rate_limited",
    ),
)
LLM_OUTCOMES = _values(
    "ok",
    "timeout",
    "rate_limited",
    "unavailable",
    "authentication",
    "refused",
    "invalid_response",
    "cancelled",
    "error",
)
LLM_REQUESTS = _counter(
    "eshop_llm_requests_total",
    "Calls that reached the model provider; provider errors are all but ok and cancelled.",
    provider=KNOWN,
    outcome=LLM_OUTCOMES,
)
LLM_DURATION = Metric(
    "eshop_llm_request_duration_seconds",
    Kind.HISTOGRAM,
    "Time of one provider call.",
    {"provider": KNOWN},
    (0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10, 20, 30, 60),
)
LLM_TOKENS = _counter(
    "eshop_llm_tokens_total",
    "Tokens the provider reported.",
    provider=KNOWN,
    kind=_values("input", "output", "cache_write", "cache_read"),
)
TOOL_CALLS = _counter(
    "eshop_assistant_tool_calls_total",
    "Tool calls by outcome; denials are the outcomes that start with denied_.",
    tool=KNOWN,
    outcome=_values(
        "ok",
        "denied_unknown_tool",
        "denied_not_allow_listed",
        "denied_insufficient_scope",
        "call_limit",
        "rate_limited",
        "invalid_input",
        "failed",
        "timeout",
        "invalid_output",
    ),
)
GATEKEEPER_RESULTS = _values(
    "allowed",
    "external_llm_disabled",
    "external_sources_disabled",
    "provider_unknown",
    "provider_disabled",
    "operation_not_allowed",
    "invalid_cost",
    "gatekeeper_unavailable",
    "concurrency_limit_reached",
    "quota_minute_exhausted",
    "quota_hour_exhausted",
    "quota_day_exhausted",
    "budget_day_exhausted",
    "budget_month_exhausted",
    "token_budget_request",
    "token_budget_session",
    "token_budget_day",
    "token_budget_ip",
    "token_budget_turn",
    "token_budget_real_provider_off",
    "spend_budget_day",
    "spend_budget_month",
    "spend_budget_real_provider_off",
    "spend_price_unknown",
)
GATEKEEPER_CHECKS = _counter(
    "eshop_gatekeeper_checks_total",
    "Gatekeeper decisions; result is allowed or the reason of the denial (budgets: *budget*).",
    provider=KNOWN,
    check=_values("request", "tokens"),
    result=GATEKEEPER_RESULTS,
)
TOKENS_DAY, REQUESTS_DAY = "tokens_day", "requests_day"
SPEND_DAY, SPEND_MONTH = "spend_day_cents", "spend_month_cents"
BUDGETS = _values(TOKENS_DAY, REQUESTS_DAY, SPEND_DAY, SPEND_MONTH)
BUDGET_USED = _gauge(
    "eshop_gatekeeper_budget_used",
    "Use of the budgets of the model and of approved providers this UTC day or month.",
    provider=KNOWN,
    budget=BUDGETS,
)
BUDGET_LIMIT = _gauge(
    "eshop_gatekeeper_budget_limit",
    "The budgets; 0 means that nothing may be spent, no series means no limit.",
    provider=KNOWN,
    budget=BUDGETS,
)
RATE_LIMITED = _counter(
    "eshop_rate_limited_total",
    "Requests refused with 429, once per rule that refused.",
    rule=KNOWN,
)

# --- Business -------------------------------------------------------------------------------
CHECKOUTS = _counter(
    "eshop_checkouts_total",
    "Submitted checkouts: success is paid; replayed is a repeated submission.",
    outcome=_values(
        "paid",
        "payment_failed",
        "replayed",
        "cart_empty",
        "cart_changed",
        "out_of_stock",
        "address_not_found",
        "key_reused",
        "error",
    ),
)
PAYMENTS = _counter(
    "eshop_payments_total",
    "Simulated payment attempts of new orders.",
    outcome=_values("approved", "declined", "processing_error"),
)
INVENTORY_ADJUSTMENTS = _counter(
    "eshop_inventory_adjustments_total",
    "Saved back-office stock adjustments.",
    reason=_values("received", "returned", "damaged", "lost", "correction"),
)

# --- Watchdog -------------------------------------------------------------------------------
WATCHDOG_STATE = _gauge(
    "eshop_watchdog_state",
    "1 for the current state of the component, 0 for its other states.",
    component=_values(
        "database",
        "redis",
        "api",
        "worker",
        "queue",
        "jobs",
        "dead_letters",
        "schedules",
        "gatekeeper",
    ),
    state=_values("ok", "degraded", "failed", "unknown"),
)
WATCHDOG_ANSWER = _gauge(
    "eshop_watchdog_answer_seconds",
    "Time of the last answer to the Watchdog; absent when there was none.",
    dependency=_values("database", "redis", "api"),
)
WATCHDOG_LAST_ROUND = _gauge(
    "eshop_watchdog_last_round_timestamp_seconds",
    "Unix time of the last completed round, whatever it found: the Watchdog's own heartbeat.",
)

COMMON_METRICS = (DB_POOL_CONNECTIONS, DB_POOL_LIMIT, GATEKEEPER_CHECKS)
API_METRICS = (
    *COMMON_METRICS,
    HTTP_REQUESTS,
    HTTP_DURATION,
    HTTP_IN_PROGRESS,
    DEPENDENCY_UP,
    SAMPLE_OK,
    ASSISTANT_TURNS,
    ASSISTANT_DURATION,
    ASSISTANT_FALLBACKS,
    LLM_REQUESTS,
    LLM_DURATION,
    LLM_TOKENS,
    TOOL_CALLS,
    RATE_LIMITED,
    CHECKOUTS,
    PAYMENTS,
    INVENTORY_ADJUSTMENTS,
)
WORKER_METRICS = (
    *COMMON_METRICS,
    JOBS_FINISHED,
    JOB_DURATION,
    IMPORTS_FINISHED,
    IMPORT_ROWS,
    IMPORT_RATE,
)
# The numbers of the whole system: they have to survive an API that is down (SHOP-090).
WATCHDOG_METRICS = (
    WATCHDOG_STATE,
    WATCHDOG_ANSWER,
    WATCHDOG_LAST_ROUND,
    SAMPLE_OK,
    DB_SERVER_CONNECTIONS,
    DB_SERVER_LIMIT,
    JOBS_QUEUE_DEPTH,
    JOBS_OLDEST_DUE_AGE,
    JOBS_RETRYING,
    JOBS_DEAD_LETTERS,
    JOBS_NEW_DEAD_LETTERS,
    WORKER_BEAT_AGE,
    WORKERS_ALIVE,
    WORKERS_SILENT,
    SCHEDULE_OVERDUE,
    BUDGET_USED,
    BUDGET_LIMIT,
)

# Span attributes: keyword in the code -> name in the trace (OpenTelemetry names where they exist).
SPAN_ATTRIBUTES: Mapping[str, str] = {
    "correlation_id": "eshop.correlation_id",
    "method": "http.request.method",
    "route": "http.route",
    "status": "http.response.status_code",
    "db_system": "db.system.name",
    "operation": "db.operation.name",
    "job_type": "eshop.job.type",
    "attempt": "eshop.job.attempt",
    "step": "eshop.assistant.step",
    "tool": "gen_ai.tool.name",
    "provider": "gen_ai.provider.name",
    "model": "gen_ai.request.model",
    "tokens_in": "gen_ai.usage.input_tokens",
    "tokens_out": "gen_ai.usage.output_tokens",
    "outcome": "eshop.outcome",
    "error": "error.type",
}
