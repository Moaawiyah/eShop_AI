"""Password policy (NFR-SEC-002): length boundaries, common passwords, email, NFKC."""

from __future__ import annotations

import pytest

from app.modules.auth.password_policy import (
    COMMON_PASSWORDS_FILE,
    PolicyViolation,
    check_password,
    common_passwords,
)

EMAIL = "ada@example.com"


@pytest.mark.parametrize(
    ("length", "expected"),
    [
        (11, PolicyViolation.TOO_SHORT),
        (12, None),
        (128, None),
        (129, PolicyViolation.TOO_LONG),
    ],
)
def test_length_boundaries(length: int, expected: PolicyViolation | None) -> None:
    password = ("Zq7!" * 40)[:length]
    assert check_password(password, email=EMAIL) is expected


def test_no_composition_rules() -> None:
    assert check_password("all lowercase words here", email=EMAIL) is None
    assert check_password("111111111111x", email=EMAIL) is None


def test_common_passwords_are_rejected_case_insensitively() -> None:
    assert check_password("1q2w3e4r5t6y", email=EMAIL) is PolicyViolation.COMMON
    assert check_password("1Q2W3E4R5T6Y", email=EMAIL) is PolicyViolation.COMMON


def test_password_equal_to_email_is_rejected() -> None:
    email = "someone.long@example.com"
    assert check_password(email, email=email) is PolicyViolation.SAME_AS_EMAIL
    assert check_password(email.upper(), email=email) is PolicyViolation.SAME_AS_EMAIL


def test_nfkc_normalization_applies_before_checks() -> None:
    fullwidth_common = "１ｑ２ｗ３ｅ４ｒ５ｔ６ｙ"  # noqa: RUF001 - intentional lookalike input
    assert check_password(fullwidth_common, email=EMAIL) is PolicyViolation.COMMON
    ligatures = "ﬁ" * 6  # six code points, twelve after NFKC ("fi" x 6)
    assert len(ligatures) == 6
    assert check_password(ligatures, email=EMAIL) is None


def test_bundled_list_only_holds_policy_length_entries() -> None:
    entries = common_passwords()
    assert len(entries) > 50_000
    assert all(12 <= len(entry) <= 128 for entry in entries)
    assert "SecLists" in COMMON_PASSWORDS_FILE.read_text(encoding="utf-8")[:400]
