"""Job errors (ADR-0016): handlers signal how a failure must be treated."""

from __future__ import annotations


class JobError(Exception):
    """Base class for runner errors; messages are stored redacted and truncated."""


class TransientJobError(JobError):
    """A failure worth retrying later (timeout, unavailable dependency)."""


class LeaseLostError(TransientJobError):
    """This execution no longer owns the job (its lease expired and was reclaimed). The handler
    must stop without writing anything more; the execution that took over decides the outcome."""


class PermanentJobError(JobError):
    """A failure no retry can fix (invalid payload): the job goes straight to the DLQ."""


class JobNotFoundError(JobError):
    """No job has this ID."""


class InvalidJobStateError(JobError):
    """The requested action is not allowed in the job's current state."""
