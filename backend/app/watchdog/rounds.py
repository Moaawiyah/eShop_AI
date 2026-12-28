"""One round after the other until the process is told to stop (SHOP-090)."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time

from app.core.settings import Settings
from app.core.telemetry.catalog import WATCHDOG_STATE
from app.watchdog.checks import Round, judge
from app.watchdog.probes import Probe, Questions
from app.watchdog.report import Report
from app.watchdog.states import Tracker

logger = logging.getLogger(__name__)
COMPONENTS = sorted(WATCHDOG_STATE.labels["component"] or ())


class Rounds:
    def __init__(self, settings: Settings, questions: Questions, report: Report) -> None:
        limit = settings.watchdog_limit_seconds
        self._settings = settings
        self._report = report
        self._database = Probe(questions.ask_database, limit)
        self._jobs = Probe(questions.ask_jobs, limit)
        self._redis = Probe(questions.ask_redis, limit)
        self._budgets = Probe(questions.ask_budgets, limit)
        self._api = Probe(questions.ask_api, limit)
        self._started = time.monotonic()
        now = time.time()
        self._trackers = {
            name: Tracker(settings.watchdog_rounds_to_change, now) for name in COMPONENTS
        }

    async def run(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                await self.round()
            except Exception:  # no heartbeat for this round; the next one may work
                logger.exception("Watchdog round failed")
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), self._settings.watchdog_interval_seconds)

    async def round(self) -> None:
        """All questions side by side, so the slowest one sets the time of the round."""
        found = Round(
            *await asyncio.gather(
                self._database.answer(),
                self._jobs.answer(),
                self._redis.answer(),
                self._budgets.answer(),
                self._api.answer(),
            )
        )
        now = time.time()
        uptime = time.monotonic() - self._started
        for name, verdict in judge(found, self._settings, uptime).items():
            change = self._trackers[name].observe(verdict, now)
            if change is None:
                continue
            worse = change.after > change.before
            logger.log(
                logging.WARNING if worse else logging.INFO,
                "Watchdog state changed",
                extra={
                    "component": name,
                    "state_before": change.before.label,
                    "state": change.after.label,
                    "reason": change.reason or None,
                },
            )
        self._report.complete(found, self._trackers)
