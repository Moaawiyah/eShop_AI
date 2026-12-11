"""Server-side masking of personal fields (SHOP-044)."""

from __future__ import annotations

import pytest

from app.modules.users import mask_email, mask_name


@pytest.mark.parametrize(
    ("email", "masked"),
    [
        ("john@example.test", "j***@example.test"),
        ("a@b.co", "a***@b.co"),
        ("first.last+tag@sub.example.test", "f***@sub.example.test"),
        ("@example.test", "***"),
        ("no-at-sign", "***"),
    ],
)
def test_mask_email_keeps_one_character_and_the_domain(email: str, masked: str) -> None:
    assert mask_email(email) == masked


@pytest.mark.parametrize(
    ("name", "masked"),
    [("Ada Lovelace", "A*** L***"), ("Ada", "A***"), ("  Jean  Luc ", "J*** L***"), ("  ", "***")],
)
def test_mask_name_hides_the_length_of_each_word(name: str, masked: str) -> None:
    assert mask_name(name) == masked
