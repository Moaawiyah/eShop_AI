"""Shopper requirements as attribute filters, grounded in the shopper's own words.

The model may propose attribute constraints, but a constraint is applied only when the shopper's
text supports it (ADR-0022: the model cannot invent a requirement). Support is derived from the
category's own attribute schema: a boolean attribute is supported by its name or a synonym in the
text ("5G", "wireless", "noise cancelling"); a numeric attribute by a number the shopper typed next
to a compatible unit ("27 inch", "144 Hz", "1.3 kg", "4 lb"). Constraints we derive from the text
this way are applied even when the model proposed nothing. Whatever cannot be applied is reported,
by a fixed template, so the reply never claims a full match it did not make.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from pydantic import BaseModel, ConfigDict

from app.modules.ai.intent import AttributeConstraint

NUMBER = r"(?<![\w.$,])(\d+(?:\.\d+)?)"
# schema unit (lowercase) -> (words the shopper may write, factor from that word to the unit)
UNIT_WORDS: dict[str, dict[str, float]] = {
    "in": {"in": 1, "inch": 1, "inches": 1, '"': 1, "″": 1},
    "hz": {"hz": 1, "hertz": 1},
    "kg": {"kg": 1, "kgs": 1, "kilo": 1, "kilos": 1, "kilogram": 1, "kilograms": 1,
           "lb": 0.45359237, "lbs": 0.45359237, "pound": 0.45359237, "pounds": 0.45359237},
    "h": {"h": 1, "hr": 1, "hrs": 1, "hour": 1, "hours": 1},
    "gb": {"gb": 1, "tb": 1000},
    "mp": {"mp": 1, "megapixel": 1, "megapixels": 1},
    "mah": {"mah": 1},
    "ms": {"ms": 1},
    "w": {"w": 1, "watt": 1, "watts": 1},
    "ghz": {"ghz": 1},
    "mbps": {"mbps": 1},
    "dpi": {"dpi": 1},
}  # fmt: skip
BOOLEAN_SYNONYMS: dict[str, tuple[str, ...]] = {
    "noise_cancelling": ("noise canceling", "anc", "active noise cancelling"),
    "wireless": ("wireless", "bluetooth", "cordless"),
    "has_5g": ("5g",),
    "has_cellular": ("cellular", "lte"),
    "adaptive_sync": ("freesync", "g sync", "gsync", "adaptive sync"),
    "stylus_support": ("stylus", "pencil"),
    "surround_sound": ("surround",),
    "usb_c_power_delivery": ("usb c",),
}
# Requirement words we recognise even when the category has no such attribute (reported then).
KNOWN_TERMS: dict[str, str] = {
    "5g": "5G",
    "wireless": "wireless",
    "bluetooth": "Bluetooth",
    "noise cancelling": "noise cancelling",
    "noise canceling": "noise cancelling",
    "waterproof": "waterproof",
    "stylus": "stylus",
    "cellular": "cellular",
    "oled": "OLED",
}
MAXIMUM_CUES = ("under", "below", "less than", "lighter than", "max", "maximum", "up to", "at most",
                "no more than", "within", "shorter than", "smaller than")  # fmt: skip
MINIMUM_CUES = ("over", "above", "at least", "min", "minimum", "more than", "from", "bigger than",
                "faster than", "longer than")  # fmt: skip
EXACT_UNITS = frozenset({"in"})  # "a 27 inch monitor" means 27, not "at least 27"
MAXIMUM_BY_DEFAULT = frozenset({"kg"})  # "a 1.3 kg laptop" is a weight limit
NEGATION = re.compile(r"(?:\bno|\bwithout|\bnot|\bnon)[\s-]+(?:\w+\s+){0,1}$")
UNWANTED = re.compile(
    r"\b(?:not?|non|without|never|avoid|anything but|except|hate|isn t|isnt|don t|dont|isn't|don't)"
    r"[\s-]+(?:(?:want|like|need|be|a|an|any|to|have|buy|get)\s+){0,4}$"
)
MAX_LABEL = 40


class AttributeInfo(BaseModel):
    """What the catalog says about one attribute of a category (public schema data)."""

    model_config = ConfigDict(frozen=True)

    key: str
    name: str
    data_type: str
    unit: str | None = None
    filterable: bool = True  # False: the catalog cannot filter on it; checked in code on specs


@dataclass(frozen=True, slots=True)
class Resolved:
    applied: list[AttributeConstraint] = field(default_factory=list)  # all, also for follow-ups
    post: list[AttributeConstraint] = field(
        default_factory=list
    )  # the part the catalog cannot filter
    unapplied: list[str] = field(default_factory=list)  # labels from fixed vocabularies only


def normalize(text: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9\"″.]+", " ", text.lower().replace("-", " ")).split())


def _phrases(info: AttributeInfo) -> list[str]:
    name = normalize(info.name)
    found = [name, *(normalize(s) for s in BOOLEAN_SYNONYMS.get(info.key, ()))]
    if name.endswith(" support"):
        found.append(name.removesuffix(" support"))
    return [p for p in dict.fromkeys(found) if p]


def _mentions(text: str, phrase: str) -> re.Match[str] | None:
    return re.search(rf"(?<![a-z0-9]){re.escape(phrase)}(?![a-z0-9])", text)


def _boolean(info: AttributeInfo, text: str) -> AttributeConstraint | None:
    for phrase in _phrases(info):
        match = _mentions(text, phrase)
        if match:
            negated = NEGATION.search(text[: match.start()]) is not None
            return AttributeConstraint(key=info.key, values=["false" if negated else "true"])
    return None


def _unit_values(info: AttributeInfo, text: str) -> list[tuple[float, int]]:
    """Numbers typed next to a unit word compatible with the attribute: `(value, position)`."""
    words = UNIT_WORDS.get((info.unit or "").lower())
    if words is None:
        return []
    alternatives = "|".join(re.escape(w) for w in sorted(words, key=len, reverse=True))
    pattern = rf"{NUMBER}\s?(?:{alternatives})(?![a-z0-9])"
    found: list[tuple[float, int]] = []
    for match in re.finditer(pattern, text.lower()):
        unit_word = match.group()[len(match.group(1)) :].strip()
        found.append((round(float(match.group(1)) * words[unit_word], 6), match.start()))
    return found


def _numeric(info: AttributeInfo, text: str) -> AttributeConstraint | None:
    unit = (info.unit or "").lower()
    values = _unit_values(info, text)
    if not values:
        return None
    value, position = values[0]
    before = text.lower()[max(0, position - 24) : position]
    if any(cue in before for cue in MAXIMUM_CUES):
        return AttributeConstraint(key=info.key, maximum=value)
    if any(cue in before for cue in MINIMUM_CUES):
        return AttributeConstraint(key=info.key, minimum=value)
    if unit in EXACT_UNITS:
        return AttributeConstraint(key=info.key, minimum=value, maximum=value)
    if unit in MAXIMUM_BY_DEFAULT:
        return AttributeConstraint(key=info.key, maximum=value)
    return AttributeConstraint(key=info.key, minimum=value)


def derive(text: str, schema: Sequence[AttributeInfo]) -> list[AttributeConstraint]:
    """Constraints the text itself states for this category's attributes. A unit shared by
    several attributes (GB: memory, storage) is ambiguous and left to the explicit RAM and
    storage phrasings."""
    normal = normalize(text)
    units = [(a.unit or "").lower() for a in schema if a.data_type == "numeric" and a.unit]
    derived: list[AttributeConstraint] = []
    for info in schema:
        if info.data_type == "boolean":
            found = _boolean(info, normal)
        elif info.data_type == "numeric" and info.unit and units.count(info.unit.lower()) == 1:
            found = _numeric(info, text)
        else:
            found = None
        if found is not None:
            derived.append(found)
    return derived


# Attribute key -> (words a shopper writes, the catalog values that satisfy them), `realworld`.
VALUE_WORDS: dict[str, tuple[tuple[str, tuple[str, ...]], ...]] = {
    "resolution": (
        (r"4k|uhd|ultra hd|2160p", ("3840 x 2160",)),
        (r"1440p|qhd|quad hd", ("2560 x 1440",)),
        (r"1080p|full hd|fhd", ("1920 x 1080",)),
        (r"5k", ("5120 x 2880",)),
    ),
    "panel_type": ((r"oled", ("OLED", "QD-OLED")), (r"qled", ("QLED",)), (r"ips", ("IPS",))),
    "wifi_standard": (
        (r"wi ?fi 7", ("Wi-Fi 7",)),
        (r"wi ?fi 6e", ("Wi-Fi 6E",)),
        (r"wi ?fi 6", ("Wi-Fi 6", "Wi-Fi 6 (802.11ax)", "Wi-Fi 6E")),
    ),
}
VALUE_LABELS = {
    "resolution": "resolution",
    "panel_type": "panel type",
    "wifi_standard": "Wi-Fi standard",
    "wireless": "wired",
}


def named_values(text: str) -> list[AttributeConstraint]:
    """Text values the shopper asked for by a common name ("4K", "OLED", "WiFi 7")."""
    normal = normalize(text)
    found: list[AttributeConstraint] = []
    for key, options in VALUE_WORDS.items():
        for words, values in options:
            match = re.search(rf"(?<![a-z0-9])(?:{words})(?![a-z0-9])", normal)
            if match and not NEGATION.search(normal[: match.start()]):
                found.append(AttributeConstraint(key=key, values=list(values)))
                break
    wired = _mentions(normal, "wired")
    if wired and not _mentions(normal, "wireless"):
        unwanted = UNWANTED.search(normal[: wired.start()]) is not None
        found.append(AttributeConstraint(key="wireless", values=["true" if unwanted else "false"]))
    return found


SIZE_TOLERANCE = 0.55  # makers call a 54.6-inch screen "55 inch"


def nominal_sizes(found: Resolved, schema: Sequence[AttributeInfo]) -> Resolved:
    """An exact screen size as a class of sizes: genuine products record the measured one."""
    inches = {a.key for a in schema if (a.unit or "").lower() == "in"}

    def widen(c: AttributeConstraint) -> AttributeConstraint:
        if c.key not in inches or c.minimum is None or c.minimum != c.maximum:
            return c
        low, high = round(c.minimum - SIZE_TOLERANCE, 2), round(c.minimum + SIZE_TOLERANCE, 2)
        return c.model_copy(update={"minimum": max(low, 0.0), "maximum": high})

    return Resolved(
        [widen(c) for c in found.applied], [widen(c) for c in found.post], found.unapplied
    )


def supported(constraint: AttributeConstraint, text: str, schema: Sequence[AttributeInfo]) -> bool:
    """Does the shopper's text back a model-proposed constraint? Booleans need the attribute's
    name or a synonym; numbers need a typed number with a compatible unit equal to a bound;
    text attributes need every proposed value in the text."""
    info = next((a for a in schema if a.key == constraint.key), None)
    if info is None:
        return False
    normal = normalize(text)
    if info.data_type == "boolean":
        return any(_mentions(normal, p) for p in _phrases(info))
    if info.data_type == "numeric":
        bounds = {b for b in (constraint.minimum, constraint.maximum) if b is not None}
        typed = {v for v, _ in _unit_values(info, text)}
        return bool(bounds) and bounds <= typed
    return bool(constraint.values) and all(
        _mentions(normal, normalize(value)) for value in constraint.values
    )


def _label(info: AttributeInfo | None) -> str:
    return (info.name if info else "an unrecognised requirement")[:MAX_LABEL]


def resolve(
    text: str,
    schema: Sequence[AttributeInfo],
    *,
    trusted: Iterable[AttributeConstraint],
    proposed: Iterable[AttributeConstraint],
    trusted_labels: dict[str, str] | None = None,
    values_cover: bool = False,
) -> Resolved:
    """The constraints to apply and the requirements that could not be applied.

    `trusted` are the shopper's explicit RAM or storage sizes and the previous turn's filters;
    `proposed` come from the model and need support. Everything is checked against `schema`."""
    by_key = {a.key: a for a in schema}
    applied: dict[str, AttributeConstraint] = {}
    unapplied: list[str] = []
    for constraint in trusted:
        if constraint.key in by_key:
            applied[constraint.key] = constraint
        else:
            unapplied.append((trusted_labels or {}).get(constraint.key, "a requirement"))
    for constraint in proposed:
        if constraint.key in applied:
            continue
        if supported(constraint, text, schema):
            applied[constraint.key] = constraint
        else:
            unapplied.append(_label(by_key.get(constraint.key)))
    for derived in derive(text, schema):
        applied[derived.key] = derived  # the shopper's own words win over any proposal
    normal = normalize(text)
    for term, label in KNOWN_TERMS.items():
        if _mentions(normal, term) and not _covered(term, schema, applied, values_cover):
            unapplied.append(label)
    chosen = list(applied.values())[:3]
    post = [c for c in chosen if not by_key[c.key].filterable]
    return Resolved(applied=chosen, unapplied=list(dict.fromkeys(unapplied)), post=post)


def _covered(
    term: str,
    schema: Sequence[AttributeInfo],
    applied: dict[str, AttributeConstraint],
    values_cover: bool,
) -> bool:
    """`values_cover` (`realworld`): an applied text value ("OLED") meets the requirement too."""
    return any(
        a.key in applied
        and (
            any(term in p or p in term for p in _phrases(a))
            or (values_cover and any(term in v.lower() for v in applied[a.key].values))
        )
        for a in schema
    )


def holds(constraint: AttributeConstraint, value: bool | float | str | None) -> bool:
    """Does a product's spec value satisfy the constraint? A missing value never does."""
    if value is None:
        return False
    if isinstance(value, bool):
        return [str(value).lower()] == [v.lower() for v in constraint.values]
    if isinstance(value, int | float):
        low = constraint.minimum is None or value >= constraint.minimum
        high = constraint.maximum is None or value <= constraint.maximum
        return low and high
    return not constraint.values or value.lower() in {v.lower() for v in constraint.values}


def notice_for(unapplied: Sequence[str]) -> str | None:
    """A fixed sentence naming what was not applied (labels come from fixed vocabularies and
    catalog attribute names, never from model text)."""
    if not unapplied:
        return None
    return "I could not apply these requirements: " + ", ".join(unapplied[:5]) + "."
