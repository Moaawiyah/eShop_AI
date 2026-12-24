"""The shopper labels are frozen, complete and consistent with the seeded catalog."""

from __future__ import annotations

from collections import Counter

import pytest
from sqlalchemy import Engine, text

from ai_truth import Truth
from shopper_data import FROZEN_SHA256, SHOPPER, ShopperCase, labels_sha256, load_shopper_cases
from shopper_known_failures import HELD_OUT, VISIBLE
from shopper_truth import expected_products, verdicts

VISIBLE_CASES = load_shopper_cases(held_out=False)
HELD_OUT_CASES = load_shopper_cases(held_out=True)
ALL = VISIBLE_CASES + HELD_OUT_CASES


def test_labels_are_frozen() -> None:
    """Never change a label to make a run pass. A factual correction needs a changelog entry."""
    assert labels_sha256() == FROZEN_SHA256
    assert FROZEN_SHA256 in (SHOPPER / "CHANGELOG.md").read_text("utf-8")


def test_the_set_has_its_size_and_a_held_out_third() -> None:
    assert (len(VISIBLE_CASES), len(HELD_OUT_CASES)) == (60, 30)
    assert len({c.id for c in ALL}) == len(ALL)
    assert {c.group for c in HELD_OUT_CASES} == {c.group for c in VISIBLE_CASES}


def test_known_failures_name_existing_visible_cases_and_categories() -> None:
    sizes = Counter(c.group for c in HELD_OUT_CASES)
    assert set(VISIBLE) <= {c.id for c in VISIBLE_CASES}
    assert all(0 < count <= sizes[group] for group, (count, _) in HELD_OUT.items())


@pytest.mark.parametrize("case", ALL, ids=lambda c: "held-out" if c.held_out else c.id)
def test_label_agrees_with_the_catalog(case: ShopperCase, demo_catalog: Engine, truth: Truth) -> None:  # fmt: skip
    label = case.label
    if label.category:
        expected = expected_products(verdicts(demo_catalog, label))
        assert bool(expected) == (label.outcome != "no_match")
    active = {row.slug for row in truth.rows if row.status == "active"}
    assert set(label.named_slugs) <= active
    with demo_catalog.connect() as conn:
        brands = set(conn.execute(text("SELECT name FROM brands")).scalars())
    assert {*label.brands_include, *label.brands_exclude} <= brands
    assert not brands & set(label.unknown_brands)
