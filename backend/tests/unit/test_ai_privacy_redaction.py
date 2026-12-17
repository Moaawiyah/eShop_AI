"""Free-text personal data typed by the shopper (NFR-AI-003, SHOP-082): what is masked, what is
left alone (product language), and the residual signals of strict mode."""

from __future__ import annotations

import pytest

from app.core.pii_patterns import has_residual_signals
from app.core.redaction import redact_text


def masked(text: str) -> str:
    return redact_text(text).text


@pytest.mark.parametrize(
    ("text", "secret"),
    [
        ("my name is Ada Lovelace and I need a laptop", "Ada"),
        ("my name is ada lovelace, need a phone", "lovelace"),
        ("My name's Grace Hopper", "Hopper"),
        ("I'm John Smith, looking for a monitor", "Smith"),
        ("Hi, I am Maria Garcia Lopez and want a TV", "Garcia"),
        ("a gift for John Smith under $500", "Smith"),
        ("a laptop for my wife Mary Jones", "Jones"),
        ("buying this for Emma", "Emma"),
        ("ship to Jane Doe please", "Doe"),
        ("deliver to Robert", "Robert"),
        ("Mr Okafor wants a tablet", "Okafor"),
        ("Dr. Chen asked for a camera", "Chen"),
        ("call me Ishmael about a phone", "Ishmael"),
    ],
)
def test_names_in_conversational_patterns_are_masked(text: str, secret: str) -> None:
    result = redact_text(text)
    assert secret not in result.text
    assert "[name]" in result.text
    assert result.name
    assert result.changed


@pytest.mark.parametrize(
    "text",
    [
        "12 Baker Street, London",
        "I live at 221b Baker Street",
        "send it to 4 Privet Drive",
        "1600 Pennsylvania Avenue NW",
        "742 Evergreen Terrace",
        "10 downing st",
        "apt 4B please",
        "Suite 200",
        "PO Box 1234",
        "my zip code is 94105",
        "postcode SW1A 1AA",
        "London SW1A 1AA",
        "Springfield, IL 62704",
        "Ottawa K1A 0B1",
    ],
)
def test_addresses_and_postcodes_are_masked(text: str) -> None:
    result = redact_text(text)
    assert result.address
    assert "[address]" in result.text
    for fragment in ("Baker", "Privet", "Pennsylvania", "Evergreen", "Downing", "downing"):
        assert fragment not in result.text
    assert not any(c.isdigit() for c in result.text), result.text


@pytest.mark.parametrize(
    "text",
    [
        "my ssn is 123-45-6789",
        "SSN: 078-05-1120 thanks",
        "social security number 123456789",
        "national insurance number AB 12 34 56 C",
        "passport number X1234567 is mine",
        "NI AB123456C",
    ],
)
def test_national_ids_are_masked(text: str) -> None:
    result = redact_text(text)
    assert result.identity
    assert "[id]" in result.text
    assert not any(c.isdigit() for c in result.text), result.text


@pytest.mark.parametrize(
    "text",
    [
        "pay to DE89 3704 0044 0532 0130 00",
        "iban GB82WEST12345698765432",
        "FR14 2004 1010 0505 0001 3M02 606",
        "account number 12345678",
        "acct no: 0012-3456-78",
        "routing number 021000021",
        "sort code 12-34-56",
    ],
)
def test_iban_and_bank_references_are_masked(text: str) -> None:
    result = redact_text(text)
    assert result.identity
    assert "[account]" in result.text
    assert not any(c.isdigit() for c in result.text), result.text


@pytest.mark.parametrize(
    "text",
    [
        "born on 12/03/1990",
        "my date of birth is 1990-03-12",
        "DOB: 03.12.1990",
        "I was born March 3rd 1990",
        "born in 1985",
        "I was born 3 March 1990",
    ],
)
def test_dates_of_birth_are_masked(text: str) -> None:
    result = redact_text(text)
    assert result.identity
    assert "[dob]" in result.text
    assert "1990" not in result.text
    assert "1985" not in result.text


@pytest.mark.parametrize(
    "text",
    [
        "order #123456 never arrived",
        "my order number is ORD-884213",
        "account id: 99887766",
        "customer number 55443322",
        "invoice INV-2024-0099 refers",
    ],
)
def test_personal_account_and_order_references_are_masked(text: str) -> None:
    result = redact_text(text)
    assert result.identity
    assert "[reference]" in result.text
    assert not any(c.isdigit() for c in result.text), result.text


@pytest.mark.parametrize(
    "text",
    [
        "I need a laptop for video editing under $1,500",
        "16 GB RAM and 512 GB SSD, 14 inch, 144 Hz",
        "27 inch 4K monitor with 99% sRGB",
        "Sony WH-1000XM5 headphones",
        "Galaxy S24 5GB variant",
        "iPhone 15 Pro Max 256 GB",
        "RTX 4090 graphics card",
        "2 TB external drive and a 1 TB SSD drive",
        "4 way speaker system",
        "between $500.00 and $1,200.50",
        "5000 mAh battery, 65 W charger, 120 fps",
        "model 4 and 12 inch tablet for Mac Pro users",
        "a laptop for Adobe Photoshop and Final Cut",
        "compare the Dell XPS 13 and the MacBook Air",
        "gift for my dad under 300 dollars",
        "Order a keyboard under $100",
        "a case for the Pixel 8 Pro",
        "laptop for a student, from Dell or HP",
        "tv with 3 HDMI ports and 55 inch screen",
        "it was born from a gaming need, 240 Hz",
        "for Windows 11 and for Mac",
        "with Intel Core i7-13700H and 32 GB",
    ],
)
def test_product_language_is_left_alone(text: str) -> None:
    result = redact_text(text)
    assert result.text == text
    assert not result.changed


def test_masks_never_contain_the_matched_text_and_cues_stay() -> None:
    text = masked("my name is Ada Lovelace, ship to Jane Doe, 12 Baker Street, born on 12/03/1990")
    assert text == "my name is [name], ship to [name], [address], born on [dob]"


@pytest.mark.parametrize(
    ("text", "kept"),
    [
        ("Where is my order 10234?", "order"),
        ("my account number 12345678 is locked", "account"),
        ("passport number X1234567", "passport"),
        ("born on 12/03/1990", "born"),
    ],
)
def test_the_cue_word_survives_so_the_refusal_classifier_still_sees_it(
    text: str, kept: str
) -> None:
    from app.modules.ai.refusal import classify

    result = redact_text(text)
    assert kept in result.text
    if kept in ("order", "account"):
        assert classify(result.text) is not None  # still refused as an order or account request


def test_existing_contact_masking_still_works_alongside() -> None:
    result = redact_text("Ada, ada@example.test, 555 123 4567, 4111 1111 1111 1111")
    assert (result.email, result.phone, result.card) == (True, True, True)


def test_a_name_without_a_cue_phrase_passes_documented_limit() -> None:
    # Documented limitation (SECURITY 11): no cue phrase, no known first name.
    assert masked("Lovelace needs a laptop") == "Lovelace needs a laptop"


# --- residual signals (strict mode) --------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "my number is on the form",  # a cue whose value was not masked
        "ssn 12",
        "reach me @ada_l",
        "please check 4839201",
        "Ada Lovelace needs a laptop",
        "my address is somewhere nice",
        "I live at the coast",
    ],
)
def test_residual_signals_are_found_after_redaction(text: str) -> None:
    result = redact_text(text)
    assert result.residual, result.text


@pytest.mark.parametrize(
    "text",
    [
        "a laptop under $1,500 with 16 GB RAM",
        "1,500,000 yen budget",
        "a 65000 mAh power bank",
        "my name is Ada Lovelace",  # masked: nothing residual left
        "ship to Jane Doe, 12 Baker Street",
        "Compare Dell XPS 13 and MacBook Air",
        "Show Samsung Galaxy phones",
        "Compare the Vexel Strider 15 Gaming Laptop and the Orbiton Titan 17 Gaming Laptop",
        "Show me the Zorbex Phantom laptop under $500",
        "",
    ],
)
def test_clean_or_fully_masked_text_has_no_residual_signals(text: str) -> None:
    assert not redact_text(text).residual, redact_text(text).text


def test_has_residual_signals_is_pure_on_redacted_text() -> None:
    assert not has_residual_signals("[name] [address] [id] [dob] [account] [reference]")


@pytest.mark.parametrize(
    "text",
    ["For Daniel Smith, a laptop", "To Daniel Smith please", "FOR Daniel Smith", "with Mary Jones"],
)
def test_the_first_name_cue_words_match_in_any_case(text: str) -> None:
    result = redact_text(text)
    assert result.name
    assert "Daniel" not in result.text
    assert "Mary" not in result.text


@pytest.mark.parametrize(
    "text",
    ["For daniel smith", "For Dell XPS users", "To Mac Pro owners", "with Sony headphones"],
)
def test_the_name_list_itself_stays_case_sensitive(text: str) -> None:
    assert redact_text(text).text == text
