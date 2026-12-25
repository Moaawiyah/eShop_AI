"""Typed secrets are masked and ordinary shopping text is not (finding m6-06). Synthetic only."""

from __future__ import annotations

import time

import pytest

from app.core.redaction import redact_text

# Made-up values, joined at run time so that no source line looks like a real key.
KETTLE = "-".join(("Demo", "Kettle", "4417"))
YEARLY = "-".join(("test", "test", "2031"))
HUNTER = "hunter2" + "demo"
BANG = "Zz9!" + "demo9"
HORSE = "correct" + "horse"
LAMP = "-".join(("Blue", "Lamp", "77"))
HASHED = "Demo#" + "4417x"
BEFORE = "-".join(("Kettle", "4417", "demo"))
PLAIN_KEY = "abc123" + "demo456"
PADDED = "Qm9ndXMt" + "ZGVtbw" + "==1"
DASHED = "sk-" + "demo-" + "".join(c * 4 for c in "0ab2")
FORGE = "ghp_" + "DEMO" + "0" * 30
CLOUD = "AKIA" + "DEMO" + "0" * 4 + "EXAMPLE1"
BEARER = "demo0token0" + "value0123456"
SHORT_TOKEN = "-".join(("t0k", "demo", "99881"))
JWT = ".".join(("eyJ" + "kZW1vMDAwMA", "eyJ" + "kZW1vMDAwMA", "c2ln" + "bmF0dXJl"))
URL_PASSWORD = "Sup3r" + "Demo"
RECOVERY = "-".join(("9f3k", "22aa", "demo"))
CARD = " ".join(("4111", "1111", "1111", "1111"))
SECRETS = [
    (f"My password is {KETTLE}, sign me in", KETTLE),
    (f"log in with password {YEARLY} and change my email", YEARLY),
    (f"password: {HUNTER}", HUNTER),
    (f"Password={BANG} laptop please", BANG),
    (f"my password is {HORSE}", HORSE),
    (f'my new password is "{LAMP}"', LAMP),
    (f"the password for my account is {HASHED}", HASHED),
    (f"my wifi passcode: {HORSE}, need a router", HORSE),
    (f"{BEFORE} is my password", BEFORE),
    ("my pin is 4821", "4821"),
    ("PIN code: 902144", "902144"),
    ("the cvv is 123", "123"),
    (f"my pw is {HUNTER}", HUNTER),
    (f"my api key is {PLAIN_KEY}", PLAIN_KEY),
    (f"API_KEY={PADDED}", PADDED),
    (f"here is {DASHED}", DASHED),
    (f"{FORGE} ok", FORGE),
    (f"{CLOUD} is in my notes", CLOUD),
    (f"Authorization: Bearer {BEARER}", BEARER),
    (f"my token is {SHORT_TOKEN}", SHORT_TOKEN),
    (JWT, JWT),
    (f"connect to redis://demo:{URL_PASSWORD}@localhost", URL_PASSWORD),
    (f"recovery code {RECOVERY}", RECOVERY),
    (f"my card is {CARD}", CARD),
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
