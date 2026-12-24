"""Numeric requirements the shopper typed: a number, its unit or noun, and the bound meant.

Every bound cue has to sit directly next to the number, so "under $900 with 16 GB" never turns
the memory size into a maximum.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from app.modules.ai.attributes import AttributeInfo

NUM = r"\d{1,3}(?:,\d{3})+|\d{1,6}(?:\.\d+)?"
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
    "mb/s": {"mb/s": 1, "mbps": 1},
    "mt/s": {"mt/s": 1, "mhz": 1},
    "dpi": {"dpi": 1},
}  # fmt: skip
COUNT_WORDS = {  # attributes without a unit are counted by their noun
    "ports": ("port", "ports"),
    "cores": ("core", "cores"),
    "nodes": ("node", "nodes"),
    "lan_ports": ("lan port", "lan ports", "ethernet port", "ethernet ports"),
}
MEMORY_NOUN = r"(?:video memory|graphics memory|vram|ram|memory)"
STORAGE_NOUN = r"(?:ssd|storage|hdd|nvme|disk|drive|space)"
_GAP = r"(?: (?:a|an|of|the))*[ -]?"
BEFORE = re.compile(
    r"\b(?:(?P<lt>under|below|less than|lighter than|smaller than|shorter than)"
    r"|(?P<le>no more than|not more than|up to|at most|max(?:imum)?(?: of)?|within)"
    r"|(?P<ge>at least|no less than|min(?:imum)?(?: of)?|from|starting at)"
    r"|(?P<gt>over|above|more than|bigger than|larger than|longer than|faster than|higher than))"
    rf"{_GAP}$"
)
AFTER = re.compile(
    r" ?(?:(?P<ge>(?:or|and) (?:more|up|above|bigger|larger|higher|better|longer)\b|\+|plus\b"
    r"|min(?:imum)?\b)|(?P<le>(?:or|and) (?:less|smaller|lighter|under|below|lower)\b"
    r"|max(?:imum)?\b))"
)
EPSILON = 0.001  # "less than 10,000" excludes 10,000
EXACT_UNITS = frozenset({"in"})  # "a 27 inch monitor" means 27, not "at least 27"
MAXIMUM_BY_DEFAULT = frozenset({"kg"})  # "a 1.3 kg laptop" is a weight limit


RANGE_START = re.compile(rf"(?:\bbetween |\bfrom )?(?<![a-z0-9.,$])(?P<n>{NUM}) ?(?:-|to|and) ?$")
NOUN_AFTER = re.compile(r"(?:[ -](?:screen|display|panel|battery(?: life)?|refresh rate)\b)*")


def _after_noun(text: str, end: int) -> int:
    noun = NOUN_AFTER.match(text, end)
    return noun.end() if noun else end


@dataclass(frozen=True, slots=True)
class Bound:
    key: str
    minimum: float | None
    maximum: float | None
    span: tuple[int, int]


def _words_for(info: AttributeInfo) -> tuple[dict[str, float], str]:
    """(unit words or count nouns with their factor, the nouns that may follow them)."""
    if info.key in COUNT_WORDS:
        return dict.fromkeys(COUNT_WORDS[info.key], 1.0), ""
    unit = (info.unit or "").lower()
    noun = ""
    if unit == "gb":
        memory = info.key in ("ram_gb", "memory_gb")
        noun = MEMORY_NOUN if memory else STORAGE_NOUN
        if info.key == "capacity_gb":
            noun = rf"(?:{MEMORY_NOUN}|{STORAGE_NOUN})"
    elif info.key.startswith("battery"):
        noun = r"(?:of )?battery(?: life)?"
    return UNIT_WORDS.get(unit, {}), noun


def bounds(info: AttributeInfo, text: str, schema: Sequence[AttributeInfo]) -> list[Bound]:
    """What `text` says about one numeric attribute. GB sizes of a category with two GB
    attributes need their noun ("RAM", "storage"); TB always means storage."""
    words, noun = _words_for(info)
    if not words:
        return []
    shared = sum((a.unit or "").lower() == "gb" for a in schema) > 1
    units = "|".join(re.escape(w) for w in sorted(words, key=len, reverse=True))
    tail = rf"(?: (?:of )?{noun}(?![a-z0-9]))?" if noun else ""
    pattern = rf"(?<![a-z0-9.,$])(?P<n>{NUM})[ -]?(?P<u>{units})(?![a-z0-9])(?P<tail>{tail})"
    found: list[Bound] = []
    for match in re.finditer(pattern, text):
        unit, start, end = match["u"], match.start(), match.end()
        lead = None
        if info.unit == "GB" and shared and not match["tail"]:
            lead = re.search(rf"\b{noun}(?: of| size)?[ :]*(?:(?:at least|min) )?$", text[:start])
            if lead is None and not (unit == "tb" and info.key == "storage_gb"):
                continue
        if lead is not None:
            start = lead.start()
        value = round(float(match["n"].replace(",", "")) * words[unit], 6)
        if ranged := RANGE_START.search(text[: match.start()]):
            first = round(float(ranged["n"].replace(",", "")) * words[unit], 6)
            span = (ranged.start(), _after_noun(text, end))
            found.append(Bound(info.key, min(first, value), max(first, value), span))
            continue
        before = BEFORE.search(text[max(0, match.start() - 24) : match.start()])
        after = AFTER.match(text, end)
        if before:
            start = min(start, max(0, match.start() - 24) + before.start())
        if after:
            end = after.end()
        cue = next((k for k, v in (before.groupdict() if before else {}).items() if v), None)
        cue = cue or ("ge" if after and after["ge"] else "le" if after else None)
        unit_name = (info.unit or "").lower()
        low, high = None, None
        if cue in ("ge", "gt"):
            low = value + (EPSILON if cue == "gt" else 0)
        elif cue in ("le", "lt"):  # a weight limit includes the weight named
            high = value - (EPSILON if cue == "lt" and unit_name != "kg" else 0)
        elif unit_name in EXACT_UNITS:
            low = high = value
        elif unit_name in MAXIMUM_BY_DEFAULT:
            high = value
        else:
            low = value
        found.append(Bound(info.key, low, high, (start, _after_noun(text, end))))
    return found
