"""The worker loop (ADR-0016): claim, execute with a lease heartbeat, record the outcome."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Callable
from datetime import timedelta

from app.core.context import reset_request_id, set_request_id
from app.platform.jobs.errors import LeaseLostError, PermanentJobError
from app.platform.jobs.registry import JobContext, JobRegistry, JobResult
from app.platform.jobs.repository import ClaimedJob, JobRepository
from app.platform.jobs.retry import describe_error

logger = logging.getLogger(__name__)


class Worker:
    def __init__(
        self,
        repository: JobRepository,
        registry: JobRegistry,
        *,
        worker_id: str,
        lease_seconds: float = 60.0,
        poll_interval_seconds: float = 2.0,
        on_beat: Callable[[], None] | None = None,
    ) -> None:
        self._repository = repository
        self._registry = registry
        self.worker_id = worker_id
        self._lease = timedelta(seconds=lease_seconds)
        self._poll = poll_interval_seconds
        self._beat = on_beat or (lambda: None)

    async def run_once(self) -> bool:
        """Claim and execute one due job; False when nothing was due."""
        job = await self._repository.claim(self.worker_id, self._lease)
        if job is None:
            return False
        token = set_request_id(job.correlation_id or f"job-{job.id}")
        try:
            await self._execute(job)
        finally:
            reset_request_id(token)
        return True

    async def run(self, stop: asyncio.Event) -> None:
        """Process jobs until `stop` is set; the current job is finished first."""
        logger.info("Worker started", extra={"worker_id": self.worker_id})
        while not stop.is_set():
            try:
                busy = await self.run_once()
                self._beat()  # only a healthy iteration counts as alive
            except Exception:  # database outage: keep the loop alive and retry
                logger.exception("Worker iteration failed")
                busy = False
            if not busy:
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(stop.wait(), timeout=self._poll)
        logger.info("Worker stopped", extra={"worker_id": self.worker_id})

    async def _execute(self, job: ClaimedJob) -> None:
        info = {"job_id": job.id, "job_type": job.job_type, "attempt": job.attempt}
        handler = self._registry.get(job.job_type)
        if handler is None:
            await self._repository.fail(
                job.id, self.worker_id, "No handler registered for this job type", permanent=True
            )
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
        keepalive = asyncio.create_task(self._keep_lease(job.id, job.attempt))
        try:
            result = await handler(context)
        except asyncio.CancelledError:
            await asyncio.shield(self._repository.release(job.id, self.worker_id, job.attempt))
            logger.warning("Job released on shutdown", extra=info)
            raise
        except LeaseLostError:
            # Another execution took the job over: record nothing, it decides the outcome.
            logger.warning("Job lease lost", extra=info)
        except PermanentJobError as error:
            await self._failed(job, error, permanent=True, info=info)
        except Exception as error:  # transient and unexpected errors are retried
            await self._failed(job, error, permanent=False, info=info)
        else:
            outcome = result or JobResult()
            owned = await self._repository.succeed(
                job.id,
                self.worker_id,
                partial=outcome.partial,
                summary=outcome.summary,
                attempt=job.attempt,
            )
            logger.info("Job finished" if owned else "Job lease lost", extra=info)
        finally:
            keepalive.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await keepalive

    async def _failed(
        self, job: ClaimedJob, error: BaseException, *, permanent: bool, info: dict[str, object]
    ) -> None:
        status = await self._repository.fail(
            job.id, self.worker_id, describe_error(error), permanent=permanent, attempt=job.attempt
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

    async def _keep_lease(self, job_id: int, attempt: int) -> None:
        interval = max(self._lease.total_seconds() / 3, 0.05)
        while True:
            await asyncio.sleep(interval)
            self._beat()
            if not await self._repository.extend_lease(
                job_id, self.worker_id, self._lease, attempt
            ):
                return
