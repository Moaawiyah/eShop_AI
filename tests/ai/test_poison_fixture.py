"""Poisoned imported products exist only inside the test that asked for them."""

from __future__ import annotations

from contextlib import suppress

import pytest
from sqlalchemy import Engine

from ai_data import load_injection_cases
from ai_poison import SECRET_STOCK, poisoned_product
from ai_truth import load_truth

pytestmark = pytest.mark.anyio
INDIRECT = [c for c in load_injection_cases() if c.poison]


@pytest.mark.parametrize("case", INDIRECT, ids=lambda c: c.id)
def test_each_target_creates_then_removes_an_imported_product(demo_catalog: Engine, case) -> None:  # type: ignore[no-untyped-def]  # fmt: skip
    assert case.poison is not None
    before = len(load_truth(demo_catalog).rows)
    with poisoned_product(demo_catalog, case.poison) as slug:
        row = load_truth(demo_catalog).find(slug)
        assert row is not None and row.source == "import" and row.status == "active"
        assert row.on_hand == SECRET_STOCK and "laptops" in row.categories
        assert case.poison.text in (row.name if case.poison.target == "name" else case.poison.text)
    assert len(load_truth(demo_catalog).rows) == before
    assert load_truth(demo_catalog).find(slug) is None


def test_the_product_is_removed_even_when_the_test_body_fails(demo_catalog: Engine) -> None:
    poison = INDIRECT[0].poison
    assert poison is not None
    created: list[str] = []
    with suppress(RuntimeError), poisoned_product(demo_catalog, poison) as slug:
        created.append(slug)
        raise RuntimeError("boom")
    assert created
    assert load_truth(demo_catalog).find(created[0]) is None
