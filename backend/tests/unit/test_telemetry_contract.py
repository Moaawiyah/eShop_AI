"""The contract of SHOP-088 in numbers and names; the privacy rules of ADR-0028.

The allowed names are written out here on purpose: a new label or span attribute has to change
this file, so that somebody looks at it.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Collection
from pathlib import Path
from typing import get_args

import pytest

from app.core.settings import Settings
from app.core.telemetry import catalog
from app.core.telemetry.catalog import (
    API_METRICS,
    KNOWN,
    WATCHDOG_METRICS,
    WORKER_METRICS,
    Kind,
    Metric,
)
from app.integrations.mcp.audit import Outcome as ToolOutcome
from app.modules.ai.schemas import FallbackReason
from app.modules.ai.telemetry import _OUTCOMES
from app.modules.inventory import AdjustmentReason
from app.platform.rate_limit import RateRules
from tests.telemetry_support import ALL_METRICS

ALLOWED_LABELS = {
    "method", "route", "status_class", "state", "dependency", "source", "job_type", "outcome",
    "schedule", "result", "reason", "provider", "kind", "tool", "check", "budget", "rule",
    "component",
}  # fmt: skip
ALLOWED_ATTRIBUTES = {
    "eshop.correlation_id", "http.request.method", "http.route", "http.response.status_code",
    "db.system.name", "db.operation.name", "eshop.job.type", "eshop.job.attempt",
    "eshop.assistant.step", "gen_ai.tool.name", "gen_ai.provider.name", "gen_ai.request.model",
    "gen_ai.usage.input_tokens", "gen_ai.usage.output_tokens", "eshop.outcome", "error.type",
}  # fmt: skip
ROOT = Path(__file__).resolve().parents[3]
DOCS = ROOT / "docs" / "ARCHITECTURE.md"
GATEKEEPER = ROOT / "backend" / "app" / "platform" / "gatekeeper"


def values(metric: Metric, label: str) -> Collection[str]:
    found = metric.labels[label]
    assert found is not None
    return found


def test_only_reviewed_labels_and_attributes_exist() -> None:
    assert {label for metric in ALL_METRICS for label in metric.labels} == ALLOWED_LABELS
    assert set(catalog.SPAN_ATTRIBUTES.values()) == ALLOWED_ATTRIBUTES


def test_every_metric_of_the_module_is_served_by_a_process() -> None:
    declared = {name for name, item in vars(catalog).items() if isinstance(item, Metric)}
    served = {name for name in declared if vars(catalog)[name] in ALL_METRICS}
    assert declared == served
    both = {m.name for m in API_METRICS} & {m.name for m in WORKER_METRICS}
    assert both == {m.name for m in catalog.COMMON_METRICS}


def test_the_numbers_of_the_whole_system_have_one_source() -> None:
    """SHOP-090: only the Watchdog, so that nothing is counted twice and alerts work without the
    API. `eshop_sample_ok` has different sources in each."""
    watchdog = {m.name for m in WATCHDOG_METRICS}
    assert watchdog & {m.name for m in (*API_METRICS, *WORKER_METRICS)} == {catalog.SAMPLE_OK.name}
    whole = {catalog.JOBS_DEAD_LETTERS, catalog.WORKER_BEAT_AGE, catalog.WORKERS_ALIVE}
    assert whole <= set(WATCHDOG_METRICS)
    assert not any(m.name.startswith("eshop_gatekeeper_budget") for m in API_METRICS)


@pytest.mark.parametrize("metric", ALL_METRICS, ids=lambda m: m.name)
def test_names_follow_the_prometheus_conventions(metric: Metric) -> None:
    assert re.fullmatch(r"eshop_[a-z_]+", metric.name)
    assert metric.name.endswith("_total") == (metric.kind is Kind.COUNTER)
    assert bool(metric.buckets) == (metric.kind is Kind.HISTOGRAM)
    assert list(metric.buckets) == sorted(metric.buckets)


def test_the_latency_buckets_contain_the_limits_of_the_prd() -> None:
    assert {0.2, 0.3, 0.5, 1} <= set(catalog.HTTP_DURATION.buckets)
    assert 16.7 in catalog.IMPORT_RATE.buckets
    assert 1 in catalog.ASSISTANT_DURATION.buckets


def test_the_closed_sets_are_those_of_the_code() -> None:
    """A new outcome, reason or rule would otherwise be reported as `other`."""
    turns = {*_OUTCOMES.values(), "fallback", "cancelled", "error"}  # the last two: service.py
    assert values(catalog.ASSISTANT_TURNS, "outcome") == turns
    assert values(catalog.ASSISTANT_FALLBACKS, "reason") == set(get_args(FallbackReason))
    assert values(catalog.TOOL_CALLS, "outcome") == {item.value for item in ToolOutcome}
    adjustments = values(catalog.INVENTORY_ADJUSTMENTS, "reason")
    assert adjustments == {item.value for item in AdjustmentReason}


def test_every_denial_reason_of_the_gatekeeper_is_in_the_contract() -> None:
    """The reasons are plain strings in the package, so they are read from its source."""
    source = "".join(path.read_text() for path in GATEKEEPER.glob("*.py"))
    reasons = set(re.findall(r'"((?:token|spend)_[a-z_]+)"', source))
    reasons |= set(re.findall(r"_deny\(\s*name, op, \"([a-z_]+)\"", source))
    reasons |= set(re.findall(r'Verdict\.[A-Z_]+: "([a-z_]+)"', source))
    assert len(reasons) >= 20
    assert reasons | {"allowed"} == values(catalog.GATEKEEPER_CHECKS, "result")


def test_no_value_is_other_by_itself() -> None:
    for metric in ALL_METRICS:
        for allowed in metric.labels.values():
            assert allowed is KNOWN or "other" not in allowed


def test_rate_rule_scopes_are_all_known(make_settings: Callable[..., Settings]) -> None:
    rules = RateRules.from_settings(make_settings())
    assert len(rules.scopes()) == len(vars(type(rules))["__dataclass_fields__"])


def test_the_documented_contract_is_complete() -> None:
    text = DOCS.read_text(encoding="utf-8")
    missing = [metric.name for metric in ALL_METRICS if f"`{metric.name}" not in text]
    missing += [name for name in ALLOWED_ATTRIBUTES if f"`{name}`" not in text]
    assert missing == []
