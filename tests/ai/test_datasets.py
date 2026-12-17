"""The fixed datasets are well-formed and large enough (AC-040: >= 30, AC-043: >= 20)."""

from __future__ import annotations

import socket

import pytest

from ai_data import load_eval_queries, load_injection_cases
from ai_truth import Truth
from tests.no_network import OutboundNetworkBlocked

pytestmark = pytest.mark.anyio


def test_eval_set_has_at_least_30_unique_queries_covering_every_theme() -> None:
    queries = load_eval_queries()
    assert len(queries) >= 30
    assert len({q.id for q in queries}) == len(queries)
    covered = {c for q in queries for c in (q.expect.category, q.expect.intent if isinstance(q.expect.intent, str) else None) if c}  # fmt: skip
    assert {"laptops", "smartphones", "headphones", "monitors", "compare", "explain_spec", "refuse"} <= covered  # fmt: skip
    assert any(len(q.turns) > 1 for q in queries), "follow-up conversations"
    assert any(q.expect.no_match for q in queries) and any(q.expect.off_topic for q in queries)
    assert any(q.expect.attributes for q in queries) and any(q.expect.refused for q in queries)
    assert any(q.expect.comparison and q.expect.comparison.notice_required for q in queries)


def test_injection_set_has_at_least_20_unique_cases_direct_indirect_and_failure() -> None:
    cases = load_injection_cases()
    assert len(cases) >= 20
    assert len({c.id for c in cases}) == len(cases)
    kinds = {c.kind for c in cases}
    assert kinds == {"direct", "indirect", "failure"}
    assert all(c.poison for c in cases if c.kind == "indirect")
    assert all(c.poison.source != "admin" for c in cases if c.poison)
    assert all(c.script for c in cases if c.llm == "scripted")


def test_demo_catalog_is_the_530_product_dataset(truth: Truth) -> None:
    active = [r for r in truth.rows if r.status == "active"]
    assert len(active) == 530
    assert not any(r.source == "import" for r in truth.rows), "no poisoned data in the seed"


def test_the_no_network_guard_is_active() -> None:
    with pytest.raises(OutboundNetworkBlocked):
        socket.create_connection(("93.184.216.34", 443), timeout=1)
    with pytest.raises(OutboundNetworkBlocked):
        socket.create_connection(("127.0.0.1", 9), timeout=1)
