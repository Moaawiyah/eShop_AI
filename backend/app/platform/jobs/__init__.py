"""PostgreSQL-backed job runner and scheduler (ADR-0016, SHOP-052).

Public interface: `JobQueue` (enqueue, get, list, retry, discard, cancel), `JobRegistry`,
`hold_lease` (fencing of handler transactions), `Worker`, `WorkerPulse` and `HeartbeatReporter`
(signs of life, with `LoopTurns`), `Scheduler`, `RetryPolicy`, `job_stats` and `job_signals`
(numbers for the Watchdog),
the error types and the read models. The ORM models and `JobRepository` are private. Platform
code never imports modules; handlers are registered by the composition root (`app.handlers`).
"""

from app.platform.jobs.errors import (
    InvalidJobStateError,
    JobError,
    JobNotFoundError,
    LeaseLostError,
    PermanentJobError,
    TransientJobError,
)
from app.platform.jobs.fencing import hold_lease
from app.platform.jobs.heartbeats import HeartbeatReporter, WorkerPulse, WorkerState
from app.platform.jobs.keepalive import LOOP_CALL_SECONDS, LoopTurns
from app.platform.jobs.queue import JobQueue
from app.platform.jobs.registry import JobContext, JobHandler, JobRegistry, JobResult
from app.platform.jobs.repository import JobRepository
from app.platform.jobs.retry import RetryPolicy, redact_error
from app.platform.jobs.runner import Worker
from app.platform.jobs.schedule import Scheduler, ScheduleSpec
from app.platform.jobs.signals import JobSignals, job_signals
from app.platform.jobs.states import AttemptOutcome, JobStatus
from app.platform.jobs.stats import SCHEDULE_GRACE, JobStats, job_stats
from app.platform.jobs.views import (
    AttemptView,
    EnqueueResult,
    JobDetail,
    JobFilters,
    JobPage,
    JobView,
)

__all__ = [
    "LOOP_CALL_SECONDS",
    "SCHEDULE_GRACE",
    "AttemptOutcome",
    "AttemptView",
    "EnqueueResult",
    "HeartbeatReporter",
    "InvalidJobStateError",
    "JobContext",
    "JobDetail",
    "JobError",
    "JobFilters",
    "JobHandler",
    "JobNotFoundError",
    "JobPage",
    "JobQueue",
    "JobRegistry",
    "JobRepository",
    "JobResult",
    "JobSignals",
    "JobStats",
    "JobStatus",
    "JobView",
    "LeaseLostError",
    "LoopTurns",
    "PermanentJobError",
    "RetryPolicy",
    "ScheduleSpec",
    "Scheduler",
    "TransientJobError",
    "Worker",
    "WorkerPulse",
    "WorkerState",
    "hold_lease",
    "job_signals",
    "job_stats",
    "redact_error",
]
