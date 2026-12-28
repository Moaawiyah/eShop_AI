"""Metrics on a private Prometheus registry, limited to the contract in `catalog`.

Every label value passes `_labels`: a value outside the closed set becomes `other`, so the number
of time series is fixed at start-up whatever the callers send.
"""

from __future__ import annotations

import itertools
import logging
import math
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping

from prometheus_client import (
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    ProcessCollector,
    disable_created_metrics,
    generate_latest,
)
from prometheus_client.core import GaugeMetricFamily
from prometheus_client.registry import Collector

from app.core.telemetry.catalog import OTHER, Kind, Metric
from app.platform.telemetry.sampler import Reading

logger = logging.getLogger(__name__)
MAX_PREPARED_SERIES = 250

Known = Mapping[str, Collection[str]]


class _LiveGauges(Collector):
    """Gauges whose values are read during the scrape: from memory only, never over a network."""

    def __init__(
        self, metrics: PrometheusMetrics, wanted: Iterable[Metric], read: Callable[[], Reading]
    ) -> None:
        self._metrics, self._wanted, self._read = metrics, tuple(wanted), read

    def describe(self) -> list[GaugeMetricFamily]:
        return [GaugeMetricFamily(m.name, m.help, labels=tuple(m.labels)) for m in self._wanted]

    def collect(self) -> Iterator[GaugeMetricFamily]:
        reading = self._read()
        for metric in self._wanted:
            family = GaugeMetricFamily(metric.name, metric.help, labels=tuple(metric.labels))
            values = {  # one per combination, also when several unknown values become `other`
                self._metrics.labels(metric, dict(labels)): value
                for (found, labels), value in reading.items()
                if found is metric
            }
            for combination, value in values.items():
                family.add_metric(combination, value)
            if family.samples:  # an unknown value is absent, never an invented 0
                yield family


class PrometheusMetrics:
    """`Metrics` for one process. `live` pairs gauges with the function that reads them."""

    def __init__(
        self,
        metrics: Iterable[Metric],
        known: Known,
        live: Iterable[tuple[Iterable[Metric], Callable[[], Reading]]] = (),
    ) -> None:
        disable_created_metrics()  # type: ignore[no-untyped-call]  # one more series per counter that nothing here uses
        self.registry = CollectorRegistry(auto_describe=False)
        self._known = {name: frozenset(values) for name, values in known.items()}
        self._failed = False
        live = [(tuple(wanted), read) for wanted, read in live]
        read_live = {metric.name for wanted, _ in live for metric in wanted}
        self._instruments: dict[str, Counter | Gauge | Histogram] = {}
        for metric in metrics:
            if metric.name not in read_live:
                self._instruments[metric.name] = self._create(metric)
        for wanted, read in live:
            self.registry.register(_LiveGauges(self, wanted, read))
        ProcessCollector(registry=self.registry)  # CPU, memory, open files (Linux)

    def _create(self, metric: Metric) -> Counter | Gauge | Histogram:
        names = tuple(metric.labels)
        if metric.kind is Kind.HISTOGRAM:
            return Histogram(
                metric.name, metric.help, names, buckets=metric.buckets, registry=self.registry
            )
        if metric.kind is Kind.GAUGE:
            return Gauge(metric.name, metric.help, names, registry=self.registry)
        counter = Counter(metric.name, metric.help, names, registry=self.registry)
        # Start the series at 0: Prometheus does not see the first event of a series that appears
        # with it, so an alert would miss the first failed import. Not for the large HTTP table.
        values = [sorted(self._allowed(metric, name)) for name in names]
        if names and math.prod(len(v) for v in values) <= MAX_PREPARED_SERIES:
            for combination in itertools.product(*values):
                counter.labels(*combination)
        return counter

    def _allowed(self, metric: Metric, name: str) -> frozenset[str]:
        fixed = metric.labels[name]
        return self._known.get(name, frozenset()) if fixed is None else fixed

    def labels(self, metric: Metric, labels: Mapping[str, str]) -> tuple[str, ...]:
        """The values in the order of the contract; anything unexpected becomes `other`."""
        if labels.keys() != metric.labels.keys():
            raise ValueError(f"{metric.name} takes the labels {sorted(metric.labels)}")
        return tuple(
            labels[name] if labels[name] in self._allowed(metric, name) else OTHER
            for name in metric.labels
        )

    def _child(self, metric: Metric, labels: Mapping[str, str]) -> Counter | Gauge | Histogram:
        instrument = self._instruments[metric.name]
        values = self.labels(metric, labels)
        return instrument.labels(*values) if values else instrument

    def _report(self, action: Callable[[], None]) -> None:
        try:
            action()
        except Exception as error:  # a mistake here must not break a request; one line is enough
            if not self._failed:
                self._failed = True
                logger.warning("Metric not recorded (%s)", type(error).__name__)

    def count(self, metric: Metric, amount: float, labels: Mapping[str, str]) -> None:
        def action() -> None:
            child = self._child(metric, labels)
            assert isinstance(child, Counter)  # noqa: S101 - reported like any other mistake
            child.inc(amount)

        self._report(action)

    def observe(self, metric: Metric, value: float, labels: Mapping[str, str]) -> None:
        def action() -> None:
            child = self._child(metric, labels)
            assert isinstance(child, Histogram)  # noqa: S101
            child.observe(value)

        self._report(action)

    def change(self, metric: Metric, delta: float, labels: Mapping[str, str]) -> None:
        def action() -> None:
            child = self._child(metric, labels)
            assert isinstance(child, Gauge)  # noqa: S101
            child.inc(delta)

        self._report(action)

    def exposition(self) -> bytes:
        """The scrape answer in the Prometheus text format."""
        return generate_latest(self.registry)
