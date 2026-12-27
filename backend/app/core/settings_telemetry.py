"""Metrics and traces (SHOP-088, ADR-0028). Both are off by default.

`METRICS_*` starts a separate internal HTTP server in the API and in the worker; its port must
never be published. `TRACING_*` sends traces to an OpenTelemetry Collector (OTLP over HTTP).
"""

from __future__ import annotations

from urllib.parse import urlsplit

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings


class TelemetrySettings(BaseSettings):
    metrics_enabled: bool = False
    metrics_host: str = Field(default="127.0.0.1", min_length=1)  # in a container: 0.0.0.0
    metrics_port: int = Field(default=9464, ge=1, le=65535)  # the API's
    worker_metrics_port: int = Field(default=9465, ge=1, le=65535)
    # How often the API reads the numbers of the whole system (queue, connections, budgets).
    metrics_sample_interval_seconds: float = Field(default=15.0, ge=1, le=300)

    tracing_enabled: bool = False
    tracing_otlp_endpoint: str = "http://127.0.0.1:4318"  # the base URL; `/v1/traces` is added
    tracing_sample_ratio: float = Field(default=0.1, ge=0, le=1)  # of the traces, decided at start

    @field_validator("tracing_otlp_endpoint")
    @classmethod
    def _base_url(cls, value: str) -> str:
        url = value.strip().rstrip("/")
        try:
            parts = urlsplit(url)
            _ = parts.port  # raises ValueError for an invalid port
        except ValueError:
            parts = urlsplit("")
        if (
            parts.scheme not in ("http", "https")
            or not parts.hostname
            or url != f"{parts.scheme}://{parts.netloc}"
            or "@" in parts.netloc
        ):
            raise ValueError("TRACING_OTLP_ENDPOINT must be http(s)://host[:port]")
        return url

    @model_validator(mode="after")
    def _two_metrics_ports(self) -> TelemetrySettings:
        if self.metrics_enabled and self.metrics_port == self.worker_metrics_port:
            raise ValueError("METRICS_PORT and WORKER_METRICS_PORT must differ")
        return self
