"""Typed secrets are masked and ordinary shopping text is not (finding m6-06). Synthetic only."""

from __future__ import annotations

import time

import pytest

from app.core.redaction import redact_text

SECRETS = [
    ("My password is Demo-Kettle-4417, sign me in", "Demo-Kettle-4417"),
    ("log in with password test-test-2031 and change my email", "test-test-2031"),
    ("password: hunter2demo", "hunter2demo"),
    ("Password=Zz9!demo9 laptop please", "Zz9!demo9"),
    ("my password is correcthorse", "correcthorse"),
    ('my new password is "Blue-Lamp-77"', "Blue-Lamp-77"),
    ("the password for my account is Demo#4417x", "Demo#4417x"),
    ("my wifi passcode: correcthorse, need a router", "correcthorse"),
    ("Kettle-4417-demo is my password", "Kettle-4417-demo"),
    ("my pin is 4821", "4821"),
    ("PIN code: 902144", "902144"),
    ("the cvv is 123", "123"),
    ("my pw is hunter2demo", "hunter2demo"),
    ("my api key is abc123demo456", "abc123demo456"),
    ("API_KEY=Qm9ndXMtZGVtbw==1", "Qm9ndXMtZGVtbw==1"),
    ("here is sk-demo-0000aaaa1111bbbb2222", "sk-demo-0000aaaa1111bbbb2222"),
    ("ghp_DEMO000000000000000000000000000000 ok", "ghp_DEMO000000000000000000000000000000"),
    ("AKIADEMO0000EXAMPLE1 is in my notes", "AKIADEMO0000EXAMPLE1"),
    ("Authorization: Bearer demo0token0value0123456", "demo0token0value0123456"),
    ("my token is t0k-demo-99881", "t0k-demo-99881"),
    ("eyJkZW1vMDAwMA.eyJkZW1vMDAwMA.c2lnbmF0dXJl", "eyJkZW1vMDAwMA.eyJkZW1vMDAwMA.c2lnbmF0dXJl"),
    ("connect to redis://demo:Sup3rDemo@localhost", "Sup3rDemo"),
    ("recovery code 9f3k-22aa-demo", "9f3k-22aa-demo"),
    ("my card is 4111 1111 1111 1111", "4111 1111 1111 1111"),
]  # fmt: skip

ORDINARY = [
    "a laptop under $1,500 with 16 GB RAM and 512 GB SSD",
    "Is the Sony WH-1000XM6 better than the WH-1000XM5?",
    "Do you have a password manager for 2 laptops?",
    "a laptop with password protected storage and 1 TB",
    "is a fingerprint reader safer than a password: which is better",
    "my password is not working, how do I reset it",
    "a graphics card with a 8 pin and a 6+2 pin connector",
    "power supply with 24 pin 750W",
    "8-pin RTX 4090 adapter cable",
    "a keyboard with PIN pad and 104 keys",
    "a YubiKey 5C security key",
    "Secretlab Titan 2024 chair, or a secret santa gift under $50",
    "order #AB-2231 was for the VX-1500-2024, show me the MX-3000-2023",
    "model LAP-VEX-15-001 or SKU AST-12, 2560x1440 at 165 Hz",
    "Ryzen 7 7800X3D or i7-14700K, 32GB DDR5-6000",
    "between $800 and $1,200, at least 4000 mAh, 6.7 inch",
    "an OTP authenticator app on a phone with 128GB",
    "USB-C charger 100W for MacBook Pro 14 2023",
    'a TV for $999.99 or less, 55" 4K 120Hz',
    "token ring adapters are old, I need Wi-Fi 7",
]


@pytest.mark.parametrize(("text", "secret"), SECRETS)
def test_a_secret_is_masked(text: str, secret: str) -> None:
    result = redact_text(text)
    assert secret not in result.text, result.text
    assert result.secret or result.card


@pytest.mark.parametrize("text", ORDINARY)
def test_ordinary_shopping_text_is_left_as_typed(text: str) -> None:
    result = redact_text(text)
    assert result.text == text
    assert not result.changed


def test_a_phone_number_is_still_masked_after_a_short_prefix() -> None:
    assert "555" not in redact_text("call TX-555-123-4567").text
    assert "0199" not in redact_text("call 555-0199").text


@pytest.mark.parametrize(
    "unit",
    ["password ", "password for a ", "my pin ", "pwd=", "sk-", "eyJaaaaaaaa.", "://a:", "my aa ",
     "a is my ", "1 ", "token of x ", "-----BEGIN ", "aB1!"],
)  # fmt: skip
def test_masking_stays_fast_on_2000_hostile_characters(unit: str) -> None:
    text = (unit * 2000)[:2000]
    started = time.perf_counter()
    redact_text(text)
    assert time.perf_counter() - started < 0.5
