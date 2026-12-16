"""GTIN check digits (AC-023, FR-IMP-008)."""

from __future__ import annotations

import pytest

from app.modules.imports.gtin import gtin_check_digit, is_valid_gtin


@pytest.mark.parametrize(
    "value",
    ["96385074", "12345670", "036000291452", "4006381333931", "00012345600012", "10012345678902"],
)
def test_valid_gtins_of_every_length(value: str) -> None:
    assert is_valid_gtin(value)


@pytest.mark.parametrize(
    "value",
    [
        "4006381333932",  # wrong check digit
        "036000291453",
        "1234567",  # 7 digits
        "123456789012345",  # 15 digits
        "40063813339A1",
        "",
        "\uff14\uff10\uff10\uff16\uff13\uff18\uff11\uff13\uff13\uff13\uff19\uff13\uff11",
        " 4006381333931",
    ],
)
def test_invalid_gtins_are_rejected(value: str) -> None:
    assert not is_valid_gtin(value)


def test_the_check_digit_matches_known_examples() -> None:
    assert gtin_check_digit("400638133393") == 1
    assert gtin_check_digit("03600029145") == 2
