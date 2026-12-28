"""Metrics and traces behind two small interfaces (SHOP-088, ADR-0028).

Code that has something to report calls `metrics.count(...)` or `tracing.span(...)`; it never
imports Prometheus or OpenTelemetry. The composition root (`app.bootstrap_telemetry`) installs the
real implementations of `app.platform.telemetry`; without them every call does nothing. An
import-linter contract keeps the two libraries inside that package.

`catalog` is the contract: every metric with its labels and their allowed values, and every span
attribute. Nothing else can be reported, so no call site can leak personal data by accident.
"""
