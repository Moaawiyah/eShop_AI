"""The Prometheus adapter: closed label sets, no exceptions to the caller, absent values."""

from __future__ import annotations

import logging

import pytest

from app.core.telemetry import catalog, metrics
from app.core.telemetry.catalog import OTHER, Kind, Metric
from app.platform.telemetry import PrometheusMetrics, Reading
from tests.telemetry_support import ALL_METRICS, SETS, parse, recorded_metrics, series, value

EMAIL = "ada@example.com"


def test_an_unexpected_value_becomes_other() -> None:
    with recorded_metrics() as recorded:
        metrics.count(catalog.HTTP_REQUESTS, method="GET", route=f"/u/{EMAIL}", status_class="2xx")
        metrics.count(catalog.TOOL_CALLS, tool=EMAIL, outcome=EMAIL)
        metrics.count(catalog.RATE_LIMITED, rule=EMAIL)
        assert value(recorded, catalog.TOOL_CALLS, tool="other", outcome="other") == 1
        assert value(recorded, catalog.RATE_LIMITED, rule="other") == 1
        assert EMAIL not in recorded.exposition().decode()


def test_the_number_of_series_does_not_grow_with_the_values() -> None:
    with recorded_metrics() as recorded:
        metrics.count(catalog.RATE_LIMITED, rule="first")
        before = len(parse(recorded.exposition()))
        for number in range(500):
            metrics.count(catalog.RATE_LIMITED, rule=f"r{number}")
        assert len(parse(recorded.exposition())) == before


LABELLED = [metric for metric in ALL_METRICS if metric.labels]


@pytest.mark.parametrize("metric", LABELLED, ids=lambda m: m.name)
def test_unknown_names_add_one_combination_to_each_metric(metric: Metric) -> None:
    """Whatever its kind, and also when it is read during the scrape."""
    unknown = [dict.fromkeys(metric.labels, f"{EMAIL}/{n}") for n in range(100)]
    reading: Reading = {(metric, tuple(labels.items())): 1.0 for labels in unknown}
    live = PrometheusMetrics([metric], SETS, [((metric,), lambda: reading)])
    with recorded_metrics() as recorded:
        before = parse(recorded.exposition())
        for labels in unknown:
            if metric.kind is Kind.COUNTER:
                metrics.count(metric, **labels)
            elif metric.kind is Kind.HISTOGRAM:
                metrics.observe(metric, 1, **labels)
            else:
                metrics.change(metric, 1, **labels)
        new = parse(recorded.exposition()).keys() - before.keys()
    others = {"le": None} | dict.fromkeys(metric.labels, OTHER)
    assert new
    assert len({name for name, _ in new}) <= 3  # a histogram has three kinds of series
    assert all(others[name] in (None, value) for _, labels in new for name, value in labels)
    lines = [line for line in live.exposition().decode().splitlines() if line[:6] == "eshop_"]
    assert len(lines) == 1


def test_a_forbidden_label_is_not_recorded_and_does_not_raise(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with recorded_metrics() as recorded, caplog.at_level(logging.WARNING):
        for _ in range(3):
            metrics.count(catalog.RATE_LIMITED, rule="signin", email=EMAIL)
        assert value(recorded, catalog.RATE_LIMITED, rule="signin") == 0
        assert EMAIL not in recorded.exposition().decode()
    assert [r.getMessage() for r in caplog.records] == ["Metric not recorded (ValueError)"]


def test_counters_start_at_zero_so_that_the_first_failure_is_an_increase() -> None:
    with recorded_metrics() as recorded:
        parsed = parse(recorded.exposition())
        assert series(parsed, "eshop_imports_total", outcome="failed") == 0
        assert series(parsed, "eshop_jobs_finished_total", job_type="demo", outcome="failed") == 0


def test_a_live_gauge_without_a_value_is_absent() -> None:
    wanted = (catalog.JOBS_DEAD_LETTERS, catalog.DB_POOL_LIMIT)
    adapter = PrometheusMetrics(wanted, {}, [(wanted, lambda: {(catalog.DB_POOL_LIMIT, ()): 7})])
    text = adapter.exposition().decode()
    assert "eshop_db_pool_limit 7.0" in text
    assert "eshop_jobs_dead_letters" not in text


def test_nothing_happens_while_metrics_are_off() -> None:
    assert not metrics.enabled()
    metrics.count(catalog.RATE_LIMITED, rule="signin")
    metrics.observe(catalog.ASSISTANT_DURATION, 1)
    metrics.change(catalog.HTTP_IN_PROGRESS, 1)
