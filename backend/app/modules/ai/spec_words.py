"""Text and yes/no requirements: the catalog's own values and the words shoppers use for them."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from app.modules.ai.attributes import AttributeInfo
from app.modules.ai.wording import prepare

RESOLUTIONS = {
    "3840x2160": ("4k", "uhd", "ultra hd", "2160p"),
    "3440x1440": ("ultrawide", "uwqhd"),
    "2560x1440": ("1440p", "qhd", "wqhd", "2k monitor", "2k display", "2k screen", "2k resolution"),
    "1920x1080": ("1080p", "full hd", "fhd"),
}
SPELLED_VALUES = {"usb c": ("type c", "usbc"), "wifi 6e": ("wifi6e",), "wifi 7": ("wifi7",)}
BOOLEAN_SYNONYMS: dict[str, tuple[str, ...]] = {
    "noise_cancelling": ("noise canceling", "anc", "active noise cancelling", "noise cancellation"),
    "wireless": ("wireless", "bluetooth", "cordless"),
    "has_5g": ("5g",),
    "has_cellular": ("cellular", "lte"),
    "adaptive_sync": ("freesync", "g sync", "gsync", "adaptive sync"),
    "stylus_support": ("stylus", "pencil"),
    "surround_sound": ("surround",),
}
ANTONYMS = {"wireless": ("wired",)}
# words of a value that do not identify it on their own
GENERIC = frozenset(
    "usb open desktop portable mini integrated graphics class core inch pcie multi platform none "  # noqa: SIM905
    "over ear forge trinova os tv".split()
)
NEGATION = re.compile(r"(?:\bno|\bwithout|\bnot|\bnon)[ -]+(?:(?:a|an|any|the) )?(?:\w+ )?$")
OR_BETWEEN = re.compile(r"(?: ?[/,] ?| (?:or|nor) (?:a |an )?)")
NOUNS = re.compile(
    r"(?:[ -](?:switch(?:es)?|panel|resolution|display|screen|connector|interface|generation"
    r"|format|support|capability|operating system|ports?|connection|processor|cpu|chip))*"
)


@dataclass(frozen=True, slots=True)
class Choice:
    key: str
    values: tuple[str, ...]  # empty: the request contradicts itself
    span: tuple[int, int]


def normalize(text: str) -> str:
    """Prepared text with hyphens as spaces (same length as the prepared text)."""
    return prepare(text).replace("-", " ")


def _phrases(info: AttributeInfo) -> list[str]:
    name = normalize(info.name)
    found = [name, *(normalize(s) for s in BOOLEAN_SYNONYMS.get(info.key, ()))]
    if name.endswith(" support"):
        found.append(name.removesuffix(" support"))
    return [p for p in dict.fromkeys(found) if p]


def aliases(values: Sequence[str]) -> dict[str, set[str]]:
    """Shopper phrase -> the catalog values it can mean."""
    table: dict[str, set[str]] = {}
    for value in values:
        norm = normalize(value)
        if norm == "none":
            continue
        words = {norm, *RESOLUTIONS.get(norm, ()), *SPELLED_VALUES.get(norm, ())}
        words |= {w for w in norm.split() if len(w) > 2 and w.isalpha() and w not in GENERIC}
        words |= set(re.findall(r"\b(?:[a-z]{1,2} \d{3}|[a-z]\d|m\.2|pcie \d\.\d)\b", norm))
        if norm.startswith("hdr"):
            words.add("hdr")
        for word in words:
            table.setdefault(word, set()).add(value)
    return table


def find(phrase: str, text: str) -> list[re.Match[str]]:
    return list(re.finditer(rf"(?<![a-z0-9]){re.escape(phrase)}(?![a-z0-9+])", text))


def _negated(text: str, start: int) -> int | None:
    found = NEGATION.search(text[max(0, start - 24) : start])
    return max(0, start - 24) + found.start() if found else None


def booleans(info: AttributeInfo, text: str) -> list[Choice]:
    """`text` is normalized. Negated words ("without 5G") and antonyms ("wired") mean no."""
    phrases = [(p, True) for p in _phrases(info)]
    phrases += [(p, False) for p in ANTONYMS.get(info.key, ())]
    found: list[Choice] = []
    for phrase, meaning in sorted(phrases, key=lambda p: len(p[0]), reverse=True):
        for match in find(phrase, text):
            start, end = match.span()
            if any(c.span[0] < end and start < c.span[1] for c in found):
                continue
            negation = _negated(text, start)
            value = "false" if (negation is not None) == meaning else "true"
            noun = NOUNS.match(text, end)
            span = (start if negation is None else negation, noun.end() if noun else end)
            found.append(Choice(info.key, (value,), span))
    return found


def choices(info: AttributeInfo, text: str) -> list[Choice]:
    """The values of a text attribute that `text` asks for. Several that exclude each other are
    alternatives when joined by "or", otherwise a contradiction (empty values)."""
    table = aliases(info.values)
    taken: list[tuple[int, int, set[str], int | None]] = []
    for phrase in sorted(table, key=len, reverse=True):
        for match in find(phrase, text):
            start, end = match.span()
            if not any(s < end and start < e for s, e, _, _ in taken):
                taken.append((start, end, table[phrase], _negated(text, start)))
    if not taken:
        return []
    taken.sort(key=lambda t: t[0])
    wanted: set[str] | None = None
    banned: set[str] = set()
    previous_end, spans = 0, []
    for start, end, values, negation in taken:
        noun = NOUNS.match(text, end)
        spans.append((start if negation is None else negation, noun.end() if noun else end))
        if negation is not None:
            banned |= values
        elif wanted is None:
            wanted = set(values)
        elif OR_BETWEEN.fullmatch(text[previous_end:start]):
            wanted |= values
        else:
            wanted &= values
        previous_end = spans[-1][1]
    allowed = (set(info.values) if wanted is None else wanted) - banned
    chosen = tuple(v for v in info.values if v in allowed)[:5]
    return [Choice(info.key, chosen, span) for span in spans]
