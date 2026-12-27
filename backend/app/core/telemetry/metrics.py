"""Reporting numbers: `count`, `observe` and `change` (see the package docstring).

The implementation is process-wide, like the logging configuration, because the values belong to
the process and not to one request or service object.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Protocol

from app.core.telemetry.catalog import Metric


class Metrics(Protocol):
    """Implementations never raise: a wrong metric must not break what it measures."""

    def count(self, metric: Metric, amount: float, labels: Mapping[str, str]) -> None: ...

    def observe(self, metric: Metric, value: float, labels: Mapping[str, str]) -> None: ...

    def change(self, metric: Metric, delta: float, labels: Mapping[str, str]) -> None: ...


class NoMetrics:
    def count(self, metric: Metric, amount: float, labels: Mapping[str, str]) -> None:
        return None

    observe = count
    change = count


_OFF: Metrics = NoMetrics()
_current: Metrics = _OFF


def use(metrics: Metrics | None) -> None:
    """Install the process's implementation; None turns metrics off."""
    global _current
    _current = metrics or _OFF


def current() -> Metrics:
    return _current


def enabled() -> bool:
    return _current is not _OFF


def count(metric: Metric, amount: float = 1, /, **labels: str) -> None:
    """Add to a counter."""
    _current.count(metric, amount, labels)


def observe(metric: Metric, value: float, /, **labels: str) -> None:
    """Record one value of a histogram."""
    _current.observe(metric, value, labels)


def change(metric: Metric, delta: float, /, **labels: str) -> None:
    """Move a gauge up or down."""
    _current.change(metric, delta, labels)
