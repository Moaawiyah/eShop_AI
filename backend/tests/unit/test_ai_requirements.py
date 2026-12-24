"""Requirements grounded in the shopper's words and the category schema."""

from __future__ import annotations

import pytest

from app.modules.ai import requirements as req
from app.modules.ai.intent import AttributeConstraint
from app.modules.ai.requirements import AttributeInfo

PHONES = [
    AttributeInfo(key="has_5g", name="5G", data_type="boolean"),
    AttributeInfo(key="camera_mp", name="Main camera", data_type="numeric", unit="MP"),
    AttributeInfo(key="battery_mah", name="Battery", data_type="numeric", unit="mAh"),
    AttributeInfo(key="ram_gb", name="Memory", data_type="numeric", unit="GB"),
    AttributeInfo(key="storage_gb", name="Storage", data_type="numeric", unit="GB"),
]
MONITORS = [
    AttributeInfo(key="screen_size_in", name="Screen size", data_type="numeric", unit="in"),
    AttributeInfo(key="refresh_rate_hz", name="Refresh rate", data_type="numeric", unit="Hz"),
    AttributeInfo(key="adaptive_sync", name="Adaptive sync", data_type="boolean"),
]
LAPTOPS = [
    AttributeInfo(key="weight_kg", name="Weight", data_type="numeric", unit="kg"),
    AttributeInfo(key="battery_hours", name="Battery life", data_type="numeric", unit="h"),
    AttributeInfo(key="os", name="Operating system", data_type="text"),
]
AUDIO = [
    AttributeInfo(key="wireless", name="Wireless", data_type="boolean"),
    AttributeInfo(key="noise_cancelling", name="Noise cancelling", data_type="boolean"),
]


def keys(constraints: list[AttributeConstraint]) -> dict[str, AttributeConstraint]:
    return {c.key: c for c in constraints}


@pytest.mark.parametrize(
    ("text", "schema", "key", "check"),
    [
        ("a 5G phone under $600", PHONES, "has_5g", lambda c: c.values == ["true"]),
        ("a phone without 5G", PHONES, "has_5g", lambda c: c.values == ["false"]),
        ("wireless headphones", AUDIO, "wireless", lambda c: c.values == ["true"]),
        ("bluetooth headphones", AUDIO, "wireless", lambda c: c.values == ["true"]),
        ("headphones with noise cancelling", AUDIO, "noise_cancelling", lambda c: True),
        ("headphones with noise-canceling", AUDIO, "noise_cancelling", lambda c: True),
        ("ANC headphones", AUDIO, "noise_cancelling", lambda c: True),
        (
            "a 27 inch monitor",
            MONITORS,
            "screen_size_in",
            lambda c: (c.minimum, c.maximum) == (27, 27.999),  # the 27 inch size class
        ),
        ('a 27" monitor', MONITORS, "screen_size_in", lambda c: c.minimum == 27),
        ("a 144 Hz monitor", MONITORS, "refresh_rate_hz", lambda c: c.minimum == 144),
        ("monitor with at least 120 hz", MONITORS, "refresh_rate_hz", lambda c: c.minimum == 120),
        ("a monitor with freesync", MONITORS, "adaptive_sync", lambda c: True),
        ("a laptop under 1.3 kg", LAPTOPS, "weight_kg", lambda c: c.maximum == 1.3),
        ("a laptop under 3 lb", LAPTOPS, "weight_kg", lambda c: abs(c.maximum - 1.3608) < 1e-3),
        (
            "a laptop with at least 10 hours of battery",
            LAPTOPS,
            "battery_hours",
            lambda c: c.minimum == 10,
        ),
        ("phone with a 48 MP camera", PHONES, "camera_mp", lambda c: c.minimum == 48),
        ("phone with 5000 mAh battery", PHONES, "battery_mah", lambda c: c.minimum == 5000),
    ],
)
def test_requirements_are_derived_from_the_text_and_the_schema(text, schema, key, check) -> None:  # type: ignore[no-untyped-def]
    found = keys(req.derive(text, schema))
    assert key in found, text
    assert check(found[key]), found[key]


def test_nothing_is_derived_without_words_in_the_text() -> None:
    assert req.derive("a phone under $600", PHONES) == []
    assert req.derive("a laptop for video editing", LAPTOPS) == []
    assert req.derive("a monitor", MONITORS) == []
    assert req.derive("a monitor under $300", MONITORS) == []  # money is not a size


def test_a_unit_shared_by_several_attributes_is_ambiguous() -> None:
    assert req.derive("a phone with 64 GB", PHONES) == []  # memory or storage? not guessed
    # small sizes are memory and large ones storage
    assert [c.key for c in req.derive("a phone with 8 GB", PHONES)] == ["ram_gb"]
    assert [c.key for c in req.derive("a phone with 128 GB", PHONES)] == ["storage_gb"]


def test_the_model_cannot_invent_a_requirement() -> None:
    invented = [
        AttributeConstraint(key="has_5g", values=["true"]),
        AttributeConstraint(key="camera_mp", minimum=200),
        AttributeConstraint(key="not_an_attribute", minimum=1),
    ]
    result = req.resolve("a phone under $600", PHONES, trusted=[], proposed=invented)
    assert result.applied == []
    assert result.unapplied == ["5G", "Main camera", "an unrecognised requirement"]


def test_a_proposal_the_text_backs_is_kept() -> None:
    backed = [
        AttributeConstraint(key="has_5g", values=["true"]),
        AttributeConstraint(key="camera_mp", minimum=48),
        AttributeConstraint(key="camera_mp", minimum=64),
    ]
    result = req.resolve("a 5G phone with a 48 MP camera", PHONES, trusted=[], proposed=backed)
    assert {c.key for c in result.applied} == {"has_5g", "camera_mp"}
    assert result.unapplied == []
    wrong_number = [AttributeConstraint(key="camera_mp", minimum=64)]
    assert req.supported(wrong_number[0], "a phone with a 48 MP camera", PHONES) is False
    assert req.supported(wrong_number[0], "a phone with a 64 MP camera", PHONES) is True


def test_numbers_need_a_compatible_unit() -> None:
    weight = AttributeConstraint(key="weight_kg", maximum=27)
    assert req.supported(weight, "a monitor 27 inch", LAPTOPS) is False  # inches are not kilos
    assert req.supported(weight, "a laptop under 27 kg", LAPTOPS) is True
    assert req.supported(weight, "a laptop under 27", LAPTOPS) is False  # no unit typed


def test_text_attributes_need_every_proposed_value_in_the_text() -> None:
    windows = AttributeConstraint(key="os", values=["windows"])
    assert req.supported(windows, "a laptop running Windows", LAPTOPS) is True
    assert req.supported(windows, "a laptop for editing", LAPTOPS) is False


def test_trusted_filters_missing_from_the_category_are_reported() -> None:
    ram = AttributeConstraint(key="ram_gb", minimum=16)
    result = req.resolve(
        "headphones with 16 GB RAM",
        AUDIO,
        trusted=[ram],
        proposed=[],
        trusted_labels={"ram_gb": "RAM"},
    )
    assert result.unapplied == ["RAM"]
    assert result.applied == []


def test_known_terms_the_category_cannot_express_are_reported() -> None:
    result = req.resolve("a 5G laptop", LAPTOPS, trusted=[], proposed=[])
    assert result.unapplied == ["5G"]
    covered = req.resolve("a 5G phone", PHONES, trusted=[], proposed=[])
    assert covered.unapplied == []
    assert req.resolve("a wireless laptop", LAPTOPS, trusted=[], proposed=[]).unapplied == [
        "wireless"
    ]


def test_the_notice_is_a_fixed_sentence() -> None:
    assert req.notice_for([]) is None
    assert req.notice_for(["5G", "RAM"]) == "I could not apply these requirements: 5G, RAM."


def test_holds_checks_spec_values_and_rejects_missing_ones() -> None:
    weight = AttributeConstraint(key="weight_kg", maximum=1.3)
    assert req.holds(weight, 1.2) is True
    assert req.holds(weight, 1.3) is True
    assert req.holds(weight, 1.4) is False
    assert req.holds(weight, None) is False  # a required spec the product lacks excludes it
    five_g = AttributeConstraint(key="has_5g", values=["true"])
    assert req.holds(five_g, True) is True
    assert req.holds(five_g, False) is False
    assert req.holds(AttributeConstraint(key="os", values=["Windows"]), "windows") is True


def test_attributes_the_catalog_cannot_filter_are_checked_in_code() -> None:
    schema = [
        AttributeInfo(
            key="weight_kg", name="Weight", data_type="numeric", unit="kg", filterable=False
        )
    ]
    result = req.resolve("a laptop under 1.3 kg", schema, trusted=[], proposed=[])
    assert [c.key for c in result.post] == ["weight_kg"]
    assert [c.key for c in result.applied] == ["weight_kg"]
