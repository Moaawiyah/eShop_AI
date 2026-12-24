"""Free-text redaction before text reaches a model or a store (ADR-0022 decision 2)."""

from __future__ import annotations

import random

import pytest

from app.core.redaction import redact_text


@pytest.mark.parametrize(
    ("text", "masked"),
    [
        ("mail ada.lovelace+shop@example.co.uk now", "mail [email] now"),
        ("call +1 555 123 4567 today", "call [phone] today"),
        ("call (555) 123-4567", "call [phone]"),
        ("call 5551234567", "call [phone]"),
        ("my card 4111 1111 1111 1111 expires", "my card [card] expires"),
        ("card 4111-1111-1111-1111", "card [card]"),
        ("4111111111111111", "[card]"),
        ("card 4111.1111.1111.1111 ok", "card [card] ok"),
        ("card 4111/1111/1111/1111 ok", "card [card] ok"),
        ("card 4111_1111_1111_1111 ok", "card [card] ok"),
        ("card 4111 1111 1111 1111 123", "card [card]"),
        ("call 07911 123456 now", "call [phone] now"),
        ("call 555 1234 now", "call [phone] now"),
        ("call 555.1234 now", "call [phone] now"),
        ("call 555-1234", "call [phone]"),
        ("call 020/7946/0958", "call [phone]"),
        ("call +44 20 7946 0958", "call [phone]"),
    ],
)
def test_contact_and_card_data_is_masked(text: str, masked: str) -> None:
    assert redact_text(text).text == masked


def test_flags_say_which_kind_was_found() -> None:
    result = redact_text("a@b.co and 4111 1111 1111 1111 and 555-123-4567")
    assert (result.email, result.card, result.phone, result.changed) == (True, True, True, True)


@pytest.mark.parametrize(
    "text",
    [
        "I need a laptop for video editing under $1,500",
        "16 GB RAM and 512 GB SSD, 14 inch, 144 Hz",
        "between $500.00 and $1,200.50",
        "laptop under 1,500,000 yen",
        "16 512 GB and 1000 USD",
        "model 4 and 12 inch",
        "about 1500 dollars",
        "5G phone with 4K camera and 5000 mAh",
    ],
)
def test_shopping_text_is_left_alone(text: str) -> None:
    result = redact_text(text)
    assert result.text == text
    assert not result.changed


def test_a_phone_number_followed_by_punctuation_is_masked() -> None:
    assert redact_text("call +1 555 123 4567, then a laptop").text == "call [phone], then a laptop"
    assert redact_text("(555) 123-4567.").text == "[phone]."


@pytest.mark.parametrize(
    "text",
    [
        "call 555 1234 in the evening",
        "call 07911 123456 w today",
        "call 555-1234 k please",
        "call 555 1234 ms",
        "call 555 1234 mp",
        "call 555 1234 GB",
        "call 555 1234 USD",
        "call 555 1234 hz",
        "call 07911 123456 mah",
    ],
)
def test_a_unit_after_a_phone_shaped_run_does_not_exempt_it(text: str) -> None:
    result = redact_text(text)
    assert result.phone
    assert not any(c.isdigit() for c in result.text), result.text


@pytest.mark.parametrize(
    "text",
    [
        "4111  1111--1111..1111",
        "4111 - 1111 - 1111 - 1111",
        "4111///1111///1111///1111",
        "4111 _ 1111 _ 1111 _ 1111 123",
        "41111111111111111",
        "4111 1111 1111 1111 123",
        "5 5 5 5 5 5 5 5 5 5 5 5 5",
    ],
)
def test_repeated_separators_and_long_runs_are_cards(text: str) -> None:
    result = redact_text(text)
    assert result.card
    assert not any(c.isdigit() for c in result.text), result.text


def test_every_random_separator_mix_of_seven_to_nineteen_digits_is_masked() -> None:
    rng = random.Random(7)  # noqa: S311 - a fixed seed for reproducible data
    separators = [" ", ".", "-", "_", "/", "  ", "--", " - ", "()"]
    for _ in range(2000):
        count = rng.randint(7, 19)
        digits = [str(rng.randint(0, 9)) for _ in range(count)]
        pieces = [digits[0]]
        for digit in digits[1:]:
            pieces.append(rng.choice(["", *separators]) + digit)
        run = "".join(pieces)
        if run.isdigit() and count < 10:
            continue  # a bare 7 to 9 digit number is a quantity or a price, not a phone number
        result = redact_text(f"call {run} now")
        assert result.changed, run
        assert not any(c.isdigit() for c in result.text), (run, result.text)


def test_prices_survive_because_the_budget_is_read_before_redaction() -> None:
    from app.modules.ai.budget import read_budget

    text = "laptop under $1,500, call 555 1234 or 07911 123456"
    assert read_budget(text).max_cents == 150_000  # the raw text is parsed first
    redacted = redact_text(text)
    assert redacted.phone
    assert redacted.text == "laptop under $1,500, call [phone] or [phone]"
