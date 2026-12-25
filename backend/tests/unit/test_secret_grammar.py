"""The product of cue, link and value: a new wording of a typed secret is covered by its parts,
not by a list of sentences. And shopping text that uses the same words is left as typed."""

from __future__ import annotations

import itertools
import time

import pytest

from app.core.redaction import redact_text

OWNERS = ["my ", "", "our wifi ", "the router "]
LINKS = [
    " is ", " is: ", " is:", " is = ", " is -> ", ": ", ":", "=", " = ", " -> ", " - ", "'s ",
    "\u2019s ", " is currently ", " is still ", " is now: ", ", it is ", " was ", " is set to ",
    " has been changed to ",
]  # fmt: skip
# Made-up values, joined at run time so that no source line looks like a real key.
MIXED = "Demo" + "9931x"
DASHED = "Demo" + "-9931"
LOWER = "demo" + "-9931x"
WORD = "hunter" + "2"
HORSE = "correct" + "horse"
SHORT = "abc" + "123"
PLAIN = SHORT + "demo"
LONG = SHORT + "def456"
CAPS = "AbC" + "123xyz"
CODE = "-".join(("9f3k", "22aa"))
CUES = {
    "password": MIXED, "Password": WORD, "passwd": DASHED, "passcode": LOWER, "pwd": MIXED,
    "pw": MIXED, "pass": WORD, "passphrase": MIXED, "pin": "4821", "PIN code": "902144",
    "pin number": "4821", "cvv": "123", "otp": "493021", "token": SHORT, "api key": PLAIN,
    "apikey": PLAIN, "secret key": CAPS, "client secret": MIXED, "access token": MIXED,
    "recovery code": CODE,
}  # fmt: skip
SPACE_LINKED = {
    "password": MIXED, "passcode": "123456", "pwd": MIXED, "pw": WORD, "pass": WORD, "pin": "4821",
    "pin number": "4821", "token": LONG, "api key": PLAIN, "otp": "493021", "cvv": "123",
}  # fmt: skip
VARIABLES = [
    "DB_PASSWORD", "DEMO_API_KEY", "AWS_SECRET_ACCESS_KEY", "password_1", "APP_TOKEN",
    "DEMO_SECRET",
    "dbPassword", "MYSQL_PWD",
]  # fmt: skip


def leaked(sentences: list[tuple[str, str]]) -> list[str]:
    return [text for text, value in sentences if value in redact_text(text).text]


def test_every_owner_cue_and_link_masks_the_value() -> None:
    product = itertools.product(OWNERS, CUES.items(), LINKS)
    assert leaked([(f"{o}{c}{link}{v} thanks", v) for o, (c, v), link in product]) == []


def test_a_value_right_after_the_cue_is_masked() -> None:
    product = itertools.product(OWNERS, SPACE_LINKED.items())
    assert leaked([(f"{o}{c} {v}", v) for o, (c, v) in product]) == []


def test_environment_variables_are_masked() -> None:
    product = itertools.product(VARIABLES, ["=", ": ", " = "], [MIXED, "abcd" + "efgh"])
    assert leaked([(f"{name}{link}{value}", value) for name, link, value in product]) == []


@pytest.mark.parametrize(
    ("text", "secret"),
    [
        ("my bank pin, it is 4821", "4821"),
        ("our wifi passphrase: Blue Horse 42", "Horse 42"),
        (f"password is: {HORSE}", HORSE),
        (f"password -> {HORSE}", HORSE),
        ("apikey=" + "abc" + "def", "abc" + "def"),
        (f"I use {MIXED} as my password", MIXED),
        (f"I use {HORSE} as my password", HORSE),
        ("Authorization: Basic " + "ZGVtbzpk" + "ZW1v", "ZGVtbzpk" + "ZW1v"),
        ("SK-" + "DEMO-" + "0000AAAA" + "1111BBBB2222", "0000AAAA" + "1111BBBB2222"),
    ],
)
def test_the_reviewed_wordings(text: str, secret: str) -> None:
    assert secret not in redact_text(text).text


SHOPPING = [
    "my pin is bent", "my old pin is bent, need LGA1700", "my PIN is 8-pin PCIe", "PSU pw: 650W",
    "security code SC-200", "backup code 2.0 software", "SSD with PIN code: 6-12 digits",
    "my token is ring", "our secret is out", "pin 1151", "a board for pin 1700", "pw 650W",
    "token ring", "24 pin", "24 pin 1000W power supply", "8 pin 3090 adapter", "8-pin 4090 cable",
    "pass 4K HDR", "HDMI pass: 4K HDR", "pass-through 100W PD hub", "game pass is $9.99",
    "Game Pass: 3 months included", "Xbox pass 12-month bundle", "a PIN pad with 104 keys",
    "pin header 2.54mm", "a 40 pin GPIO ribbon", "pinout for a 6+2 pin connector",
    "a phone with a 6-digit passcode", "passcode lock under $300", "an OTP 2FA authenticator app",
    "password manager for 2 laptops", "password for windows 11 laptop",
    "password-protected 2TB drive",
    "a laptop with TPM 2.0 and password protection", "is a password: which is better",
    "security key YubiKey 5C", "recovery drive 64GB", "backup drive 4TB under $120",
    "tokenizer course laptop 32GB", "SK-hynix-platinum-p41-2tb SSD", "secret santa gift under $50",
    "Secretlab Titan 2024 chair", "PW-750 power supply", "my pass is expired",
    "my password is wrong",
    "my password is not working", "how do I reset my password", "the pin is loose on my charger",
    "USB-C pin 24", "CPU pin count 1851", "token: 3.5mm jack", "secret: M.2 SSD",
]  # fmt: skip


@pytest.mark.parametrize("text", SHOPPING)
def test_shopping_text_with_the_same_words_is_left_as_typed(text: str) -> None:
    assert redact_text(text).text == text


@pytest.mark.parametrize(
    "text",
    [
        "TN-555-0142", "call me on UK-7911123", "ID: DE-1234567",
        "fax FR-12 34 56 78", "phone TN-1500-2024", "my number is VX 555 0142",
    ],
)  # fmt: skip
def test_a_number_after_a_two_letter_prefix_is_still_masked(text: str) -> None:
    assert "[phone]" in redact_text(text).text


@pytest.mark.parametrize("text", ["VX-1500-2024", "model MX-3000-2023, the 512 GB one"])
def test_a_model_code_stays_readable(text: str) -> None:
    assert redact_text(text).text == text


@pytest.mark.parametrize(
    "unit",
    ["my ", "pin, it is ", "pw ", "a_", "PASSWORD_", "secret_x", "pwd is now ", "use a as my ",
     "password for x ", "passphrase: ", "my pass ", "token ", "AUTHORIZATION: ", "sk-aaaa-",
     "call DE-", "our a b ", "x_token_", "="],
)  # fmt: skip
def test_masking_stays_linear_on_4000_hostile_characters(unit: str) -> None:
    text = (unit * 4000)[:4000]
    started = time.perf_counter()
    redact_text(text)
    assert time.perf_counter() - started < 0.5
