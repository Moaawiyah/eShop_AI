"""Reads the numbers of the whole system on a timer, not during a scrape (SHOP-088).

A scrape then costs no query and cannot hang, also while PostgreSQL or Redis is down. Only the API
runs a sampler. Each source has a time limit of its own; when it fails, its values disappear until
it works again, because an old queue depth looks like a healthy one. `eshop_sample_ok` tells.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable, Mapping

from app.core.telemetry.catalog import SAMPLE_OK, Metric

logger = logging.getLogger(__name__)
SOURCE_LIMIT_SECONDS = 2.0
KEPT_INTERVALS = 3  # values of a sampler that stopped are dropped after this many intervals

Labels = tuple[tuple[str, str], ...]
Reading = Mapping[tuple[Metric, Labels], float]
Source = Callable[[], Awaitable[Reading]]
Clock = Callable[[], float]


class SystemSampler:
    def __init__(
        self,
        sources: Mapping[str, Source],
        interval_seconds: float,
        *,
        limit_seconds: float = SOURCE_LIMIT_SECONDS,
        clock: Clock = time.monotonic,
    ) -> None:
        self._sources = sources
        self._interval = interval_seconds
        self._limit = limit_seconds
        self._clock = clock
        self._readings: dict[str, tuple[float, Reading]] = {}  # replaced whole, read by a thread
        self._working: dict[str, bool] = {}

    async def run(self) -> None:
        """Sample until cancelled."""
        while True:
            await self.sample()
            await asyncio.sleep(self._interval)

    async def sample(self) -> None:
        await asyncio.gather(*(self._sample(name) for name in self._sources))

    async def _sample(self, name: str) -> None:
        try:
            async with asyncio.timeout(self._limit):
                reading = await self._sources[name]()
        except Exception as error:
            self._readings.pop(name, None)
            if self._working.get(name, True):  # once per outage
                logger.warning("Metrics source %s failed (%s)", name, type(error).__name__)
            self._working[name] = False
        else:
            self._readings[name] = (self._clock(), reading)
            self._working[name] = True

    def current(self) -> Reading:
        """The last values; ages have grown since they were read. Called by the scrape thread."""
        now = self._clock()
        values: dict[tuple[Metric, Labels], float] = {}
        for name, working in list(self._working.items()):
            values[(SAMPLE_OK, (("source", name),))] = float(working)
        for at, reading in list(self._readings.values()):
            if now - at > self._interval * KEPT_INTERVALS + self._limit:
                continue
            for key, value in reading.items():
                values[key] = value + (now - at) if key[0].grows else value
        return values
