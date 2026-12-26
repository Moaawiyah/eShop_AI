"""Numeric requirements the shopper typed: a number, its unit or noun, and the bound meant.

Every bound cue has to sit directly next to the number, so "under $900 with 16 GB" never turns
the memory size into a maximum.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from app.modules.ai.attributes import AttributeInfo
from app.modules.ai.negation import Polarity, polarity
from app.modules.ai.price_cues import REJECTED_AFTER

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
    r"|(?P<le>up to|at most|max(?:imum)?(?: of)?|within)"
    r"|(?P<ge>at least|min(?:imum)?(?: of)?|from|starting at)"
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


REVERSED = {"lt": "ge", "gt": "le"}  # "not under" is a minimum, "not over" a maximum


# sizes said without "RAM" or "storage" for a product that has both
BARE_RAM_MAX, BARE_STORAGE_MIN = 32, 128
ANY_NOUN = rf"(?:{MEMORY_NOUN}|{STORAGE_NOUN})"
NOUN_FOLLOWS = re.compile(rf" (?:of )?{ANY_NOUN}\b")
SIZE_LEAD = (
    r"(?: size| capacity)?(?: ?:| of| is| (?:should|must|needs? to|has to|to) be)?"
    r" ?(?:(?:at least|min(?:imum)?(?: of)?) )?$"
)
NOUN_LEADS = re.compile(rf"\b{ANY_NOUN}{SIZE_LEAD}")
SCREEN_LEADS = re.compile(
    r"\b(?:screen|display)(?: size)?(?: ?:| of| is| (?:should|must|needs? to|has to|to) be)? ?$"
)
EITHER = re.compile(r" ?(?:or|/) ?(?:a |an )?")
# "24 or 27 inch", "13/14 inch": the sizes named before this one, each a size class of its own
SIZE_LIST = re.compile(
    rf"(?<![a-z0-9.,$])(?:(?:{NUM})(?:[ -]?(?:inch(?:es)?\b|\"))?"
    r"(?: ?, ?| ?/ ?| or (?:maybe |possibly |even )?(?:a |an )?)){1,4}$"
)
PLAUSIBLE_INCHES = (5.0, 120.0)
LIST_REACH = 60  # characters before a size that can belong to its list
ALTERNATIVE_START = re.compile(rf"(?<![a-z0-9.,$])(?P<n>{NUM}) ?(?:or|/) ?$")
RANGE_START = re.compile(rf"(?:\bbetween |\bfrom )?(?<![a-z0-9.,$])(?P<n>{NUM}) ?(?:-|to|and) ?$")
NOUN_AFTER = re.compile(r"(?:[ -](?:screen|display|panel|battery(?: life)?|refresh rate)\b)*")


# "8gb ram is not enough", "less than 16gb won't do": no bound may be read from these
SIZE_REJECTED = re.compile(
    r"[^.,;!?]{0,20}?\b(?:(?:is|are)(?:n't| not) (?:enough|ok)|not enough|too (?:little|small|low)"
    r"|(?:won't|will not|wouldn't|doesn't|does not) (?:do|work|cut it))\b"
)


def _after_noun(text: str, end: int) -> int:
    noun = NOUN_AFTER.match(text, end)
    return noun.end() if noun else end


@dataclass(frozen=True, slots=True)
class Bound:
    key: str
    minimum: float | None
    maximum: float | None
    span: tuple[int, int]
    sizes: tuple[float, ...] = ()  # alternative inch sizes: only these classes qualify


def size_class(size: float) -> tuple[float, float]:
    """A whole inch is its size class (15 includes 15.6); a decimal size is exact."""
    return size, size + 0.999 if size.is_integer() else size


def _size_list(text: str, start: int, value: float) -> tuple[int, list[float]]:
    """Where a list of alternative inch sizes ending in `value` begins, and its sizes."""
    origin = max(0, start - LIST_REACH)
    listed = SIZE_LIST.search(text[origin:start])
    if listed is None:
        return start, []
    low, high = PLAUSIBLE_INCHES
    others = [float(n) for n in re.findall(r"\d+(?:\.\d+)?", listed.group())]
    others = [n for n in others if low <= n <= high]
    return (origin + listed.start(), sorted({*others, value})) if others else (start, [])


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


def _bare_size(info: AttributeInfo, size: float, schema: Sequence[AttributeInfo]) -> bool:
    """Is a GB size with no noun clearly this attribute? Small sizes are memory, large ones
    storage; what is in between is left for the "not applied" note."""
    keys = {a.key for a in schema}
    if not {"ram_gb", "storage_gb"} <= keys:
        return False
    computer = "cpu" in keys
    if info.key == "ram_gb":
        return size <= BARE_RAM_MAX or (size == 2 * BARE_RAM_MAX and computer)
    return info.key == "storage_gb" and size >= BARE_STORAGE_MIN


def _either(found: list[Bound], text: str) -> list[Bound]:
    """ "16GB or 32GB": alternatives, so the looser bound holds."""
    joined: list[Bound] = []
    for bound in found:
        last = joined[-1] if joined else None
        if last is None or not EITHER.fullmatch(text[last.span[1] : bound.span[0]]):
            joined.append(bound)
            continue
        lows = [v for v in (last.minimum, bound.minimum) if v is not None]
        highs = [v for v in (last.maximum, bound.maximum) if v is not None]
        low = min(lows) if len(lows) == 2 else None
        high = max(highs) if len(highs) == 2 else None
        joined[-1] = Bound(bound.key, low, high, (last.span[0], bound.span[1]))
    return joined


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
        value = round(float(match["n"].replace(",", "")) * words[unit], 6)
        if info.unit == "GB" and shared and not match["tail"]:
            lead = re.search(rf"\b{noun}{SIZE_LEAD}", text[:start])
            if lead is not None:
                start = lead.start()
            elif (
                NOUN_FOLLOWS.match(text, end)
                or NOUN_LEADS.search(text[:start])
                or not _bare_size(info, value, schema)
            ):
                continue
        if info.unit == "in" and (screen := SCREEN_LEADS.search(text[:start])):
            start = screen.start()
        if info.unit == "in":
            begins, sizes = _size_list(text, match.start(), value)
            if sizes:
                found = [b for b in found if b.span[1] <= begins]  # "13 inch or 14 inch"
                top = size_class(sizes[-1])[1]
                span = (begins, _after_noun(text, end))
                found.append(Bound(info.key, sizes[0], top, span, tuple(sizes)))
                continue
        if choice := ALTERNATIVE_START.search(text[: match.start()]):
            first = round(float(choice["n"].replace(",", "")) * words[unit], 6)
            span = (choice.start(), _after_noun(text, end))
            found.append(Bound(info.key, min(first, value), None, span))
            continue
        if ranged := RANGE_START.search(text[: match.start()]):
            first = round(float(ranged["n"].replace(",", "")) * words[unit], 6)
            span = (ranged.start(), _after_noun(text, end))
            top = max(first, value)
            top = size_class(top)[1] if info.unit == "in" else top
            found.append(Bound(info.key, min(first, value), top, span))
            continue
        before = BEFORE.search(text[max(0, match.start() - 24) : match.start()])
        after = AFTER.match(text, end)
        cue = next((k for k, v in (before.groupdict() if before else {}).items() if v), None)
        negated_size = not before and not after and info.unit == "GB"
        if SIZE_REJECTED.match(text, end) or (
            negated_size and polarity(text, match.start())[0] is not Polarity.PLAIN
        ):
            continue  # "I don't want 8gb ram": reported as not applied
        if before:
            word = max(0, match.start() - 24) + before.start()
            tone, negation = polarity(text, word)
            start = min(start, word, negation)
            if tone is Polarity.NEGATED:
                cue = REVERSED.get(cue or "")
            if tone is Polarity.UNCLEAR or cue is None or REJECTED_AFTER.match(text, end):
                continue  # not applied, and reported as such: never the opposite bound
        if after:
            end = after.end()
        cue = cue or ("ge" if after and after["ge"] else "le" if after else None)
        unit_name = (info.unit or "").lower()
        low, high = None, None
        if cue in ("ge", "gt"):
            low = value + (EPSILON if cue == "gt" else 0)
        elif cue in ("le", "lt"):  # a weight limit includes the weight named
            high = value - (EPSILON if cue == "lt" and unit_name != "kg" else 0)
        elif unit_name in EXACT_UNITS:  # a whole inch is its size class: 15 includes 15.6
            low, high = size_class(value)
        elif unit_name in MAXIMUM_BY_DEFAULT:
            high = value
        else:
            low = value
        found.append(Bound(info.key, low, high, (start, _after_noun(text, end))))
    return _either(found, text)
