"""The worker loop (ADR-0016): claim, execute with a lease heartbeat, record the outcome."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from datetime import timedelta

from app.core.context import reset_request_id, set_request_id
from app.platform.jobs.errors import LeaseLostError, PermanentJobError
from app.platform.jobs.heartbeats import WorkerPulse, WorkerState
from app.platform.jobs.keepalive import (
    LOOP_CALL_SECONDS,
    beat_while_busy,
    keep_lease,
    running_beside,
)
from app.platform.jobs.registry import JobContext, JobHandler, JobRegistry, JobResult
from app.platform.jobs.repository import ClaimedJob, JobRepository
from app.platform.jobs.retry import describe_error
from app.platform.jobs.states import JobStatus
from app.platform.jobs.telemetry import Execution, observed

logger = logging.getLogger(__name__)
MAX_JOB_SECONDS = 3600.0  # generous: no job is meant to run this long (see keepalive.py)
RELEASE_SECONDS = 3.0  # part of the shutdown, which must end before the container is killed


class Worker:
    def __init__(
        self,
        repository: JobRepository,
        registry: JobRegistry,
        *,
        worker_id: str,
        lease_seconds: float = 60.0,
        poll_interval_seconds: float = 2.0,
        pulse: WorkerPulse | None = None,
        max_job_seconds: float = MAX_JOB_SECONDS,
    ) -> None:
        self._repository = repository
        self._registry = registry
        self.worker_id = worker_id
        self._lease = timedelta(seconds=lease_seconds)
        self._poll = poll_interval_seconds
        self._pulse = pulse or WorkerPulse()
        self._max_job_seconds = max_job_seconds

    async def run_once(self) -> bool:
        """Claim and execute one due job; False when nothing was due."""
        async with asyncio.timeout(LOOP_CALL_SECONDS):  # the server's silence is no error
            job = await self._repository.claim(self.worker_id, self._lease)
        if job is None:
            return False
        token = set_request_id(job.correlation_id or f"job-{job.id}")
        self._pulse.enter(WorkerState.BUSY)
        try:
            with observed(job) as execution:
                await self._execute(job, execution)
        finally:
            self._pulse.enter(WorkerState.IDLE)
            reset_request_id(token)
        return True

    async def run(self, stop: asyncio.Event) -> None:
        """Process jobs until `stop` is set; the current job is finished first."""
        logger.info("Worker started", extra={"worker_id": self.worker_id})
        while not stop.is_set():
            try:
                busy = await self.run_once()
                self._pulse.beat()  # only a healthy iteration counts as alive
            except Exception:  # database outage: keep the loop alive and retry
                logger.exception("Worker iteration failed")
                busy = False
                self._pulse.turn()  # not healthy, but the loop goes round
            if not busy:
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(stop.wait(), timeout=self._poll)
        logger.info("Worker stopped", extra={"worker_id": self.worker_id})

    async def _execute(self, job: ClaimedJob, execution: Execution) -> None:
        info: dict[str, object] = {
            "job_id": job.id,
            "job_type": job.job_type,
            "attempt": job.attempt,
        }
        handler = self._registry.get(job.job_type)
        if handler is None:
            await self._repository.fail(
                job.id, self.worker_id, "No handler registered for this job type", permanent=True
            )
            execution.outcome = "failed"
            logger.error("Job has no handler", extra=info)
            return
        logger.info("Job started", extra=info)
        context = JobContext(
            job.id,
            job.job_type,
            job.payload,
            job.attempt,
            job.correlation_id,
            job.actor_id,
            job.max_attempts,
            self.worker_id,
        )
        lease = self._lease.total_seconds()

        async def extend() -> bool:
            return await self._repository.extend_lease(
                job.id, self.worker_id, self._lease, job.attempt
            )

        async with running_beside(
            keep_lease(extend, lease, info),
            beat_while_busy(self._pulse.beat, lease, self._max_job_seconds, info),
        ):
            execution.outcome = await self._run_handler(handler, context, job, info, execution)

    async def _run_handler(
        self,
        handler: JobHandler,
        context: JobContext,
        job: ClaimedJob,
        info: dict[str, object],
        execution: Execution,
    ) -> str:
        """Run the handler and record its outcome."""
        try:
            result = await handler(context)
        except asyncio.CancelledError:
            execution.outcome = await self._give_back(job, info)
            raise
        except LeaseLostError:
            # Another execution took the job over: record nothing, it decides the outcome.
            logger.warning("Job lease lost", extra=info)
            return "lease_lost"
        except PermanentJobError as error:
            return await self._failed(job, error, permanent=True, info=info)
        except Exception as error:  # transient and unexpected errors are retried
            return await self._failed(job, error, permanent=False, info=info)
        else:
            outcome = result or JobResult()
            async with asyncio.timeout(self._lease.total_seconds()):
                owned = await self._repository.succeed(
                    job.id,
                    self.worker_id,
                    partial=outcome.partial,
                    summary=outcome.summary,
                    attempt=job.attempt,
                )
            logger.info("Job finished" if owned else "Job lease lost", extra=info)
            if not owned:
                return "lease_lost"
            return "partially_succeeded" if outcome.partial else "succeeded"

    async def _give_back(self, job: ClaimedJob, info: dict[str, object]) -> str:
        """Release the job on shutdown. If the database does not answer, its lease expires."""
        try:
            async with asyncio.timeout(RELEASE_SECONDS):
                await self._repository.release(job.id, self.worker_id, job.attempt)
        except Exception as error:
            logger.warning("Job not released", extra={**info, "error": type(error).__name__})
            return "unrecorded"
        logger.warning("Job released on shutdown", extra=info)
        return "released"

    async def _failed(
        self, job: ClaimedJob, error: BaseException, *, permanent: bool, info: dict[str, object]
    ) -> str:
        async with asyncio.timeout(self._lease.total_seconds()):  # without an answer it is lost
            status = await self._repository.fail(
                job.id,
                self.worker_id,
                describe_error(error),
                permanent=permanent,
                attempt=job.attempt,
            )
        logger.warning(
            "Job failed",
            extra={
                **info,
                "permanent": permanent,
                "next_status": status,
                "error": describe_error(error),
            },
        )
        if status is None:
            return "lease_lost"
        return "failed" if status is JobStatus.FAILED else "retried"
