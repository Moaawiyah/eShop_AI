"""Traces with OpenTelemetry, limited to the contract in `catalog`.

- The provider is private: the global one of OpenTelemetry stays unset. FastAPI, the MCP SDK and
  other libraries report to the global one, with attributes nobody here has reviewed.
- Names and values pass `_safe`; exceptions leave their type only. No events, no links.
- Nothing here waits for the Collector: spans go into a bounded queue that one background thread
  sends. A full queue drops spans. `close` gives that thread a short time and then leaves it.
- Configuration comes from `Settings` alone, not from proxies or `OTEL_*` variables. The library
  would read some of them (headers, certificates, an off switch), so start-up refuses them all.
"""

from __future__ import annotations

import logging
import os
import re
import threading
import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager

import requests  # the exporter's own client library
from opentelemetry import context as otel_context
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http import Compression
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import SpanLimits, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SpanExporter
from opentelemetry.sdk.trace.sampling import ParentBased, TraceIdRatioBased
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

from app.core.telemetry.catalog import SPAN_ATTRIBUTES
from app.core.telemetry.tracing import NO_SPAN, AttributeValue, Span

QUEUE_SPANS = 2048  # about 2 MB
BATCH_SPANS = 256
BATCH_DELAY_MS = 2000
EXPORT_LIMIT_SECONDS = 3.0
CLOSE_LIMIT_SECONDS = 2.0
PROBLEM_LOG_SECONDS = 60.0
MAX_TEXT = 128
_UNSAFE = re.compile(r"[^A-Za-z0-9_.:/{}<> -]")
_TRACEPARENT = re.compile(r"00-[0-9a-f]{32}-[0-9a-f]{16}-0[0-3]")  # flags: sampled, random
_PROPAGATOR = TraceContextTextMapPropagator()

logger = logging.getLogger(__name__)


def _safe(text: str) -> str:
    """Identifiers and route templates pass; free text loses what makes it free text."""
    return _UNSAFE.sub("_", text)[:MAX_TEXT]


def _attributes(given: Mapping[str, AttributeValue]) -> dict[str, AttributeValue]:
    """Only attributes of the contract, under their OpenTelemetry names."""
    return {
        SPAN_ATTRIBUTES[name]: _safe(value) if isinstance(value, str) else value
        for name, value in given.items()
        if name in SPAN_ATTRIBUTES
    }


class _Span:
    def __init__(self, span: trace.Span) -> None:
        self._span = span

    def set(self, **attributes: AttributeValue) -> None:
        self._span.set_attributes(_attributes(attributes))

    def rename(self, name: str) -> None:
        self._span.update_name(_safe(name))

    def fail(self, error: str) -> None:
        self.set(error=error)
        self._span.set_status(trace.StatusCode.ERROR)

    def end(self) -> None:
        self._span.end()


class _ProblemLog(logging.Handler):
    """Collector problems as one short line a minute, without addresses or stack traces."""

    def __init__(self) -> None:
        super().__init__(logging.WARNING)
        self._last = float("-inf")

    def emit(self, record: logging.LogRecord) -> None:
        now = time.monotonic()
        if now - self._last >= PROBLEM_LOG_SECONDS:
            self._last = now
            logger.warning("Traces are not exported or incomplete")


def _own_the_library_log() -> None:
    library = logging.getLogger("opentelemetry")
    library.propagate = False
    library.handlers = [_ProblemLog()]


class OtelTracer:
    def __init__(self, service: str, sample_ratio: float, exporter: SpanExporter) -> None:
        _own_the_library_log()
        self._provider = TracerProvider(
            sampler=ParentBased(TraceIdRatioBased(sample_ratio)),
            resource=Resource({"service.name": service}),  # no host name, no OTEL_* variables
            span_limits=SpanLimits(
                max_span_attributes=len(SPAN_ATTRIBUTES),
                max_events=0,
                max_links=0,
                max_span_attribute_length=MAX_TEXT,
            ),
            shutdown_on_exit=False,
        )
        self._provider.add_span_processor(
            BatchSpanProcessor(
                exporter,
                max_queue_size=QUEUE_SPANS,
                schedule_delay_millis=BATCH_DELAY_MS,
                max_export_batch_size=BATCH_SPANS,
                export_timeout_millis=EXPORT_LIMIT_SECONDS * 1000,
            )
        )
        self._tracer = self._provider.get_tracer("app")

    @contextmanager
    def _active(self, span: trace.Span) -> Iterator[Span]:
        own = _Span(span)
        with trace.use_span(
            span, end_on_exit=True, record_exception=False, set_status_on_exception=False
        ):
            try:
                yield own
            except BaseException as error:
                own.fail(type(error).__name__)
                raise

    @contextmanager
    def root(
        self, name: str, parent: str | None, attributes: dict[str, AttributeValue]
    ) -> Iterator[Span]:
        """`parent` comes from the database: anything but a well-formed value starts a trace."""
        around = otel_context.Context()
        if parent is not None and _TRACEPARENT.fullmatch(parent):
            around = _PROPAGATOR.extract({"traceparent": parent}, around)
        span = self._tracer.start_span(
            _safe(name),
            around,
            kind=trace.SpanKind.CONSUMER if "job_type" in attributes else trace.SpanKind.SERVER,
            attributes=_attributes(attributes),
        )
        with self._active(span) as own:
            yield own

    @contextmanager
    def child(self, name: str, attributes: dict[str, AttributeValue]) -> Iterator[Span]:
        if not trace.get_current_span().is_recording():
            yield NO_SPAN
            return
        with self._active(
            self._tracer.start_span(_safe(name), attributes=_attributes(attributes))
        ) as own:
            yield own

    def start(self, name: str, attributes: dict[str, AttributeValue]) -> Span:
        if not trace.get_current_span().is_recording():
            return NO_SPAN
        return _Span(
            self._tracer.start_span(
                _safe(name), kind=trace.SpanKind.CLIENT, attributes=_attributes(attributes)
            )
        )

    def trace_id(self) -> str | None:
        span = trace.get_current_span()
        if not span.is_recording():
            return None
        return trace.format_trace_id(span.get_span_context().trace_id)

    def context(self) -> str | None:
        carrier: dict[str, str] = {}
        if trace.get_current_span().is_recording():
            _PROPAGATOR.inject(carrier)
        return carrier.get("traceparent")

    def close(self, limit_seconds: float = CLOSE_LIMIT_SECONDS) -> None:
        """Send what is queued, for at most the limit. The threads are daemons, so a Collector
        that hangs cannot keep the process alive."""
        closing = threading.Thread(target=self._provider.shutdown, daemon=True)
        closing.start()
        closing.join(limit_seconds)
        if closing.is_alive():
            logger.warning("Traces not sent at shutdown: the Collector did not answer in time")


def refuse_library_variables(environment: Mapping[str, str]) -> None:
    """Names only: the headers variable usually holds a credential."""
    if found := sorted(name for name in environment if name.startswith("OTEL_")):
        raise ValueError(
            f"Remove {', '.join(found)}: with TRACING_ENABLED only TRACING_* settings apply"
        )


def build_tracer(service: str, endpoint: str, sample_ratio: float) -> OtelTracer:
    refuse_library_variables(os.environ)
    session = requests.Session()
    session.trust_env = False  # no proxy and no .netrc from the environment
    exporter = OTLPSpanExporter(
        endpoint=f"{endpoint}/v1/traces",
        timeout=EXPORT_LIMIT_SECONDS,
        compression=Compression.Gzip,
        session=session,
    )
    return OtelTracer(service, sample_ratio, exporter)
