"""Job errors (ADR-0016): handlers signal how a failure must be treated."""

from __future__ import annotations


class JobError(Exception):
    """Base class for runner errors; messages are stored redacted and truncated."""


class TransientJobError(JobError):
    """A failure worth retrying later (timeout, unavailable dependency)."""


class PermanentJobError(JobError):
    """A failure no retry can fix (invalid payload): the job goes straight to the DLQ."""


class JobNotFoundError(JobError):
    """No job has this ID."""


class InvalidJobStateError(JobError):
    """The requested action is not allowed in the job's current state."""
