"""Worker health rule (SHOP-075/076): one implementation behind both health checks.

The worker keeps two heartbeat files that must both be fresh: the *claim* heartbeat (touched by the
job loop after each iteration and, for up to an hour, while a job runs) and the *scheduler*
heartbeat (touched after each successful schedule tick). A hung or dead scheduler therefore turns
the worker unhealthy even while jobs are processed, and a long job does not. A blocked process or
a job that never ends does (app/platform/jobs/keepalive.py).

This module imports only the standard library and one constant of `app.core`, so
`python -m app.worker_health` (the Compose healthcheck) starts in about 0.1 s;
`python -m app.worker --healthcheck` calls the same `healthy`.
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

from app.core.worker_heartbeat import DEFAULT_HEARTBEAT_FILE

DEFAULT_MAX_AGE_SECONDS = 60.0
SCHEDULER_SUFFIX = ".scheduler"


def scheduler_heartbeat_path(claim_path: Path) -> Path:
    """The scheduler's heartbeat file next to the claim heartbeat."""
    return claim_path.with_name(claim_path.name + SCHEDULER_SUFFIX)


def fresh(path: Path, max_age_seconds: float, now: float | None = None) -> bool:
    """True when the file exists and was modified at most `max_age_seconds` ago."""
    try:
        age = (now if now is not None else time.time()) - path.stat().st_mtime
    except OSError:
        return False
    return age <= max_age_seconds


def healthy(claim_path: Path, max_age_seconds: float, now: float | None = None) -> bool:
    """True only while both the claim heartbeat and the scheduler heartbeat are fresh."""
    return fresh(claim_path, max_age_seconds, now) and fresh(
        scheduler_heartbeat_path(claim_path), max_age_seconds, now
    )


def main() -> int:
    """Exit code 0 when healthy; settings come from the same environment variables as the worker."""
    path = Path(os.environ.get("WORKER_HEARTBEAT_FILE") or DEFAULT_HEARTBEAT_FILE)
    try:
        max_age = float(os.environ.get("WORKER_HEALTH_MAX_AGE_SECONDS") or DEFAULT_MAX_AGE_SECONDS)
    except ValueError:
        return 1
    return 0 if healthy(path, max_age) else 1


if __name__ == "__main__":
    sys.exit(main())
