"""Telemetry settings: off by default, separate ports, a plain Collector address."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from pydantic import ValidationError

from app.core.settings import Settings

MakeSettings = Callable[..., Settings]


def test_everything_is_off_and_local_by_default(make_settings: MakeSettings) -> None:
    settings = make_settings()
    assert (settings.metrics_enabled, settings.tracing_enabled) == (False, False)
    assert settings.metrics_host == "127.0.0.1"
    assert (settings.metrics_port, settings.worker_metrics_port) == (9464, 9465)


@pytest.mark.parametrize(
    "values",
    [
        {"tracing_otlp_endpoint": "collector:4318"},
        {"tracing_otlp_endpoint": "http://user:pw@collector:4318"},
        {"tracing_otlp_endpoint": "http://collector:4318/v1/traces"},
        {"tracing_otlp_endpoint": "http://collector:4318?token=x"},
        {"tracing_sample_ratio": 1.1},
        {"metrics_enabled": True, "metrics_port": 9465},
        {"metrics_enabled": True, "metrics_port": 8000, "backend_port": 8000},
        {"metrics_sample_interval_seconds": 0},
    ],
)
def test_wrong_values_are_refused(make_settings: MakeSettings, values: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        make_settings(**values)


def test_the_collector_address_is_a_base_url(make_settings: MakeSettings) -> None:
    settings = make_settings(tracing_otlp_endpoint="http://collector:4318/")
    assert settings.tracing_otlp_endpoint == "http://collector:4318"
