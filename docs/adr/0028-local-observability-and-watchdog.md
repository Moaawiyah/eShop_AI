# ADR-0028: Local Observability and Watchdog

| Field | Value |
|---|---|
| Status | Accepted |
| Date | 2026-12-19 |
| Deciders | Project owner, approved 2026-12-19 (decisions 6 to 8 of the SHOP-084 proposal) |
| Jira | SHOP-084 |
| Implementation | Complete; M8 accepted by the project owner on 2026-12-30 |

## Context

M8 must show metrics, dashboards, traces and alerts for the application (FR-DEV-015, FR-DEV-016, NFR-OBS-003,
AC-056), the use of the Gatekeeper (FR-PLAT-005) and a Watchdog that reports but never repairs (FR-PLAT-006). All
of it has to fit beside the application in Docker's 8 GB (ADR-0027), cost nothing and keep personal data out of
telemetry. SHOP-088 implements the application's part (metrics and spans); SHOP-089 and
SHOP-090 the rest.

## Decision

Run a **small monitoring stack from pinned, plain manifests**, switched on only when needed, and a **separate
Watchdog process** from the backend image.

### Metrics and alerts

- Prometheus v3.17.0, Grafana v13.4.0, Alertmanager v0.35.1 and kube-state-metrics v2.21.0.
  Update 2026-12-27 (SHOP-089): Grafana is pinned to 13.4.1, a patch release that closes seven vulnerabilities.
- Metrics are served on a separate internal port, never through the storefront. No label holds a user, email,
  address or search text.
- Dashboards and alert rules are files in `monitoring/`. Data is kept for 24 hours, with a size limit.
- Alerts: high error rate, high latency, failed imports, AI provider errors and pod restarts (FR-DEV-016), a stopped
  worker, and 80% of the database connections. Each has a test that makes it fire.
- Alertmanager sends to Mailpit, so no message leaves the computer.

### Logs

- `kubectl logs`. The logs are already structured (NFR-OBS-001). They are lost when a pod is deleted.

### Traces

- Backend and worker send traces to one OpenTelemetry Collector (v0.167.0), which forwards them to Jaeger v2.23.0.
  **Off by default.**
- Traces contain no request bodies, query texts, SQL parameters, cookies or addresses. The Collector removes such
  fields a second time.

### Watchdog

- Its own process, so that it can report a stopped backend or worker.
- It reads database and Redis health, the age of the worker's last sign of life, queue and dead-letter size, overdue
  schedules and Gatekeeper usage.
- It **only reports**: a read-only database role and no access to the Kubernetes API.
- One alert always fires on purpose. When it disappears, alerting itself is broken.

## Alternatives Considered

| Alternative | Reason not chosen |
|---|---|
| `kube-prometheus-stack` | Installs an operator and many rules this project would not use |
| Loki with a collector | About 400 to 600 MB for logs that `kubectl logs` already shows |
| Grafana Tempo | Good, but traces can only be viewed through Grafana |
| No traces | Does not meet NFR-OBS-003 |
| Watchdog inside the backend | Goes down together with what it watches |
| Hosted monitoring | Sends data outside and may cost money |

## Consequences

**Positive**

- Every part has one purpose and can be switched off. The estimate is about 1.2 GB of limits for monitoring with
  the Watchdog, and 0.4 GB more for Jaeger.
- Alerts are tested code, not settings in a web page.

**Negative**

- No searchable log history in M8.
- The manifests are maintained by the project instead of an upstream chart.
- New Python packages for OpenTelemetry and Prometheus, justified in the pull request of SHOP-088.

## Amendment 2026-12-27 (SHOP-090): one source for the numbers of the whole system

SHOP-088 let the API report the queue, dead letters, worker beat, schedules, server connections and budgets. **The
Watchdog is now their only source**; the names stay the same. The API keeps what only it knows: its requests, business
events, Gatekeeper decisions, its pool and its own view of PostgreSQL and Redis.

- Alerts on these numbers must work while the API is down, and an API whose connection pool is full could not read
  them. The Watchdog has connections of its own.
- Two sources for one number mean twice the queries and alerts that have to choose. Several API processes would each
  report the same number.
- The API reads fewer tables only for monitoring, and the Watchdog's role can read nothing but these numbers.

Cost: without a running Watchdog these numbers are missing. That is visible: its target is down, and
`eshop_watchdog_last_round_timestamp_seconds` is absent or stops.

**How the Watchdog asks the API.** It asks `/ready` on the API's metrics port (9464). That page sends one request to
`/health/ready` on the public port over loopback, waits 2 s and answers 200 (`ready`), 503 (`not_ready`) or 504
(`no_answer`), because the metrics port has its own threads and would answer even if the event loop hangs.

| | Direct call to port 8000 | `/ready` on the metrics port |
|---|---|---|
| Callers of the public port | Frontend and Watchdog; the backend believes `X-Forwarded-For` from the pod range (risk K3 in the roadmap) | Frontend only |
| Hung event loop, closed or full public port, dependency down | Noticed | Noticed, with a reason that tells them apart |
| Way through the Service and network policy to port 8000 | Noticed in part (not the frontend's own way) | **Missed**; the frontend's checks and errors show it |
| Needs | Nothing | `METRICS_ENABLED=true` for the API; about 25 lines |

The second way is built. In a cluster the Watchdog needs outgoing connections to PostgreSQL (5432), Redis (6379), the
API's metrics port (9464) and DNS only, and incoming ones to 9466 from Prometheus; the API's port 9464 accepts
Prometheus and the Watchdog, port 8000 the frontend only.

Also decided: the Watchdog reads the Gatekeeper's counters with a Redis user that may do nothing else; growth of dead letters is counted over the last hour, so that a retry or discard cannot hide it
(FR-PLAT-014). The alert that always fires stays in Prometheus and Alertmanager: it proves the way of an alert, while
the Watchdog's heartbeat proves the Watchdog.

## Related Requirements and Tasks

- Requirements: FR-DEV-015, FR-DEV-016, FR-PLAT-005, FR-PLAT-006, NFR-OBS-003, AC-056
- Tasks: SHOP-084, SHOP-088, SHOP-089, SHOP-090
- Documents: ADR-0016 (job runner), ADR-0020 (no third-party tracing of AI calls), ADR-0027

## Reconsideration Conditions

- The DevOps AI assistant (SHOP-109) needs a searchable log history: add Loki.
- Jaeger does not fit in memory, or Grafana should show traces: use Tempo.
- The cloud platform is chosen (SHOP-093): CloudWatch may replace parts of this stack.
