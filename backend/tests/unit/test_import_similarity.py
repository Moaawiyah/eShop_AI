"""Title normalisation for probable duplicate detection (SHOP-061)."""

from __future__ import annotations

import pytest

from app.modules.catalog.import_similarity import normalise_title


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("  Acme  X-1 (Pro) ", "acme x 1 pro"),
        ("ACME x-1 PRO", "acme x 1 pro"),
        ("!!!", ""),
        ("", ""),
    ],
)
def test_titles_are_normalised_before_comparison(title: str, expected: str) -> None:
    assert normalise_title(title) == expected
