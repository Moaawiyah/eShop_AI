# ADR-0016: PostgreSQL-Backed Job Runner and Scheduler

| Field | Value |
|---|---|
| Status | Accepted |
| Date | 2026-12-16 |
| Deciders | Project owner (accepted at the M5 acceptance, 2026-12-16) |
| Jira | SHOP-051 |

## Context

M5 needs background workers, schedules, bounded retries and a dead-letter
queue (FR-PLAT-007, 008, 009, 014; NFR-REL-004). Product imports need the
states `queued`, `running`, `succeeded`, `partially_succeeded`, `failed` and
`cancelled`, a job history with counts and actor, and retries that create a
new attempt linked to the original (FR-IMP-014 to 016, AC-024, AC-047).
UD-04 left the runner open: a Redis library worker, a PostgreSQL-backed
queue or a scheduler library.

Constraints from the existing backend: Python 3.13, FastAPI with async
SQLAlchemy 2.x over `psycopg` 3, Alembic migrations applied by a separate
migrator role (ADR-0011), Redis used for sessions and rate-limit counters
under an ACL limited to `eshop:*` keys (ADR-0012, ADR-0014), a local-first
Compose stack (ADR-0006) and a layered import-linter contract. Job state must
be durable and visible to administrators, so it belongs in PostgreSQL, not in
a cache. FR-PLAT-016 requires an ADR whenever a platform component is custom.

Library facts below come from general knowledge of these projects. They were
not verified in this repository (nothing was installed and no registry was
queried), so re-verify maintenance, licence and API details before
reconsidering the decision.

## Decision

Build a **small PostgreSQL-backed job runner** as the platform component
`backend/app/platform/jobs/`, with no new runtime dependency and no queue in
Redis. It uses `SELECT ... FOR UPDATE SKIP LOCKED` on a `jobs` table through
the existing async SQLAlchemy engine and Alembic.

- **Persisted state:** `jobs` (type, payload, status, attempt counters,
  `run_at`, lease, last error, actor, correlation ID, optional
  `idempotency_key`, `retry_of`) and `job_attempts` (one row per execution
  with timestamps, outcome and error). States are the FR-IMP-014 states;
  a job that exhausted its retries is `failed` with `dead_lettered_at` set
  (the dead-letter queue is that filtered view), and discarding it records
  `discarded_at`. Retry and discard are audited through the audit service.
- **Claiming:** a worker claims due `queued` rows with `FOR UPDATE SKIP
  LOCKED`, sets `running` and a lease (`locked_by`, `locked_until`), and
  extends the lease while the handler runs. An expired lease returns the job
  to `queued`; the lost execution counts as an attempt.
- **Idempotency:** `enqueue(job_type, payload, idempotency_key)` is a unique
  insert; a repeated key returns the existing job. Handlers must be safe to
  run twice and must commit their own work in small transactions (imports
  upsert by source and external ID).
- **Retries:** a handler raises a transient error (retry) or a permanent one
  (straight to the dead-letter queue). Default 5 attempts; delay is
  `uniform(0, min(cap, base * 2^(attempt - 1)))` (full jitter), base 5 s,
  cap 15 min, all from typed settings. A total-duration limit also applies.
- **Single-run schedules:** schedules are a declarative list in settings,
  each with an enable flag that defaults to `false` for external sources.
  Every worker ticks; a tick inserts `job_schedule_slots (schedule_name,
  slot_start)` (unique) and enqueues the job in the same transaction, using
  `ON CONFLICT DO NOTHING`. Only the instance that inserts the row fires, so
  several workers never run one slot twice, and the slot table is the audit
  of what fired. Missed slots are not replayed beyond a configured window.
- **Process model:** `python -m app.worker` is the same image and codebase
  with the same bootstrap and no FastAPI, as a `worker` Compose service
  (read-only root, no extra capabilities, database credentials restricted
  like the backend, graceful shutdown that finishes or releases the current
  job). Handlers from modules are registered by the composition root;
  `app.platform` never imports modules.
- **Outbound calls from handlers** go through the integration layer and
  Gatekeeper (ADR-0003); the runner itself makes no network calls.

## Alternatives Considered

| Alternative | Reason not chosen |
|---|---|
| Procrastinate (PostgreSQL-backed library) | The closest fit, and the one to adopt if this component grows. Not chosen because it keeps its own schema and PL/pgSQL objects outside Alembic and the migrator-role conventions, uses its own connection pool next to the SQLAlchemy engine, and does not model `partially_succeeded` or retries as new linked attempts, so the domain tables for imports (FR-IMP-015, 016) would still be needed beside it. Jitter would need a custom retry strategy. It would add a library and its transitive dependencies for roughly the code it replaces |
| ARQ (Redis) | Job state lives in Redis, which is configured as a session and counter store with an ACL and no durability guarantee for history; administrators need PostgreSQL-queryable history. Asyncio-native and small, but to our knowledge in maintenance-only mode |
| Dramatiq (Redis or RabbitMQ) | Mature, but thread-based workers fit the async SQLAlchemy code poorly; state is in the broker; no persisted history, DLQ or admin view without extra code |
| Celery | Heavy dependency tree and operational surface, sync-first, state in a broker plus an optional result backend; far more than five job types need |
| RQ (Redis) | Synchronous workers, Redis-only state, no built-in schedules with single-run guarantees |
| APScheduler alone | A scheduler, not a queue: no retries, persisted attempts or DLQ; still needs a runner. Its PostgreSQL job store would be a second schema to own |
| Kubernetes CronJob / cloud scheduler | Not available in local Compose (ADR-0006); deployment-specific; no job state |
| Advisory lock per schedule tick | Session-scoped locks are fragile with pooled connections and leave no record of what fired; the unique slot row is simpler and auditable |

## Consequences

**Positive**

- No new dependency, container or credential; reuses PostgreSQL, Alembic,
  the audit service, settings and the existing test database.
- State, history, DLQ and attempt links match the PRD model exactly and are
  visible to the admin UI through normal repositories.
- Jobs can be enqueued in the same transaction as the business write that
  causes them.
- Deterministic tests: time and jitter are injected; no network.

**Negative**

- Custom code to own and test (target: well under 400 lines in total,
  split into files of about 150 lines or less), including lease and
  graceful-shutdown edge cases.
- Polling adds small latency and a constant light query load (interval from
  settings; `LISTEN/NOTIFY` may be added later without changing the model).
- Throughput is bounded by PostgreSQL; fine for the target of 1,000
  records per minute (NFR-PERF-009), where one job processes many records.

## Related Requirements and Tasks

- Requirements: FR-PLAT-007, FR-PLAT-008, FR-PLAT-009, FR-PLAT-014,
  FR-PLAT-016, FR-IMP-014, FR-IMP-015, FR-IMP-016, NFR-REL-004
- Tasks: SHOP-052, SHOP-055, SHOP-056, SHOP-057, SHOP-059
- Documents: `docs/ARCHITECTURE.md` sections 2.10, 5 and 6

## Reconsideration Conditions

Adopt a maintained library (Procrastinate first) if the component exceeds
about 600 lines excluding tests, if more than two lease or concurrency
defects are found after M5, or if jobs need priorities, multiple queues or
rate-limited concurrency groups. Revisit Redis queues only if sustained
enqueue rates exceed what PostgreSQL polling handles within the NFR-PERF
targets.

---

**Process:** never edit the decision of an accepted ADR; supersede it with a
new ADR instead.
