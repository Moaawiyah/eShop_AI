"""What a span can hold: attributes of the contract, cleaned; never messages, SQL or keys."""

from __future__ import annotations

import io
import json
import logging

import pytest
from opentelemetry import trace
from redis.asyncio import Redis
from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.pool import StaticPool

from app.core.logging import JsonFormatter
from app.core.telemetry import tracing
from app.database.query_spans import operation_of, trace_queries
from app.database.redis_spans import TracedRedis
from tests.telemetry_support import kept_spans
from tests.unit.test_telemetry_contract import ALLOWED_ATTRIBUTES

SECRET = "ada@example.com 4 Main Street"


def test_only_attributes_of_the_contract_leave_the_process() -> None:
    with kept_spans() as kept:
        with tracing.root("GET /x", method="GET", email=SECRET) as span:
            span.set(query=SECRET, route="/x/{id}", status=200)
        (one,) = kept.finished()
        assert set(one.attributes or {}) <= ALLOWED_ATTRIBUTES
        assert dict(one.attributes or {}) == {
            "http.request.method": "GET",
            "http.route": "/x/{id}",
            "http.response.status_code": 200,
        }
        assert dict(one.resource.attributes) == {"service.name": "test"}  # no host name


def test_free_text_in_an_allowed_attribute_is_cleaned_and_cut() -> None:
    with kept_spans() as kept:
        with tracing.root("name\n<script>", tool=SECRET + "'" * 500):
            pass
        (one,) = kept.finished()
        tool = str((one.attributes or {})["gen_ai.tool.name"])
        assert "@" not in tool
        assert len(tool) <= 128


def test_an_exception_leaves_its_type_only() -> None:
    with kept_spans() as kept:
        with pytest.raises(ValueError, match="Main"), tracing.root("job demo"):
            raise ValueError(SECRET)
        (one,) = kept.finished()
        assert (one.attributes or {})["error.type"] == "ValueError"
        assert one.events == ()
        assert one.status.description is None
        assert "Main" not in kept.dump()


def test_the_global_provider_of_opentelemetry_stays_unset() -> None:
    """Libraries (FastAPI, MCP) report to it, with attributes nobody here has reviewed."""
    with kept_spans() as kept:
        assert isinstance(trace.get_tracer_provider(), trace.ProxyTracerProvider)
        with trace.get_tracer("library").start_as_current_span("library span"):
            pass
        assert kept.finished() == []


@pytest.mark.parametrize(
    ("statement", "operation"),
    [
        ("SELECT 1", "SELECT"),
        ("\n  update users SET x = 1", "UPDATE"),
        ("WITH a AS (SELECT 1) SELECT 1", "OTHER"),
        ("'secret'", "OTHER"),
        ("", "OTHER"),
    ],
)
def test_a_statement_is_reduced_to_a_known_word(statement: str, operation: str) -> None:
    assert operation_of(statement) == operation


def test_sql_spans_hold_no_text_and_no_parameters() -> None:
    broken = f"SELECT '{SECRET}' FROM missing_table"  # noqa: S608 - a literal of this test
    engine = create_engine("sqlite://", poolclass=StaticPool)
    trace_queries(engine)
    with kept_spans() as kept:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
            assert kept.finished() == []  # nothing outside a trace: no noise from polling
            with tracing.root("GET /x"):
                connection.execute(text(f"SELECT '{SECRET}', :p"), {"p": SECRET})
                with pytest.raises(OperationalError):
                    connection.execute(text(broken))
        good, bad = kept.named("sqlite") or kept.named("postgresql")
        assert dict(good.attributes or {}) == {
            "db.system.name": "postgresql",
            "db.operation.name": "SELECT",
        }
        assert (bad.attributes or {})["error.type"] == "OperationalError"
        for forbidden in ("Main", "missing_table"):
            assert forbidden not in kept.dump()


@pytest.mark.anyio
async def test_redis_spans_hold_the_command_only(monkeypatch: pytest.MonkeyPatch) -> None:
    async def answer(*_: object, **__: object) -> bytes:
        return b"1"

    monkeypatch.setattr(Redis, "execute_command", answer)
    client = TracedRedis()
    with kept_spans() as kept:
        with tracing.root("GET /x"):
            await client.get(f"eshop:session:{SECRET}")
            await client.execute_command(SECRET)
        names = [span.name for span in kept.finished()]
        assert names == ["redis GET", "redis OTHER", "GET /x"]
        assert "Main" not in kept.dump()


def test_log_lines_carry_the_trace_id_only_when_it_is_recorded() -> None:
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    log = logging.getLogger("app.test.trace")
    log.propagate, log.handlers = False, [handler]
    log.setLevel(logging.INFO)
    with kept_spans() as kept:
        with tracing.root("GET /x"):
            log.info("inside")
        log.info("outside")
        (one,) = kept.finished()
    with kept_spans(sample_ratio=0), tracing.root("GET /x"):
        log.info("not sampled")
    inside, outside, unsampled = map(json.loads, stream.getvalue().splitlines())
    assert inside["trace_id"] == format(one.context.trace_id, "032x")
    assert "trace_id" not in outside
    assert "trace_id" not in unsampled


@pytest.mark.parametrize("parent", ["garbage", "00-" + "0" * 32 + "-" + "0" * 16 + "-01", SECRET])
def test_a_malformed_parent_starts_a_new_trace(parent: str) -> None:
    with kept_spans() as kept:
        with tracing.root("job demo", parent=parent):
            pass
        (one,) = kept.finished()
        assert one.parent is None


def test_a_job_continues_the_trace_of_its_request() -> None:
    with kept_spans() as kept:
        with tracing.root("POST /x"):
            context = tracing.context()
        with tracing.root("job demo", parent=context, job_type="demo"):
            pass
        request, job = kept.finished()
        assert job.context.trace_id == request.context.trace_id
        assert job.parent is not None
        assert job.parent.span_id == request.context.span_id
