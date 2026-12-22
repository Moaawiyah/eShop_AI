"""Does a question name this one product? (SHOP-128, used by `named.py`)

The longest run of shared parts decides. What stands before and after that run must fit the name
too: "Strider 7 Ultra", "Switch 3" and the "Pro Max" of another maker's phone are other models.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from app.modules.ai.name_parts import (
    CHIP,
    COUNTED,
    FEATURE_CODE,
    GENERIC,
    JOINING,
    NEUTRAL_CODE,
    NOT_SOLD,
    PART,
    PLAIN,
    QUESTION,
    VARIANTS,
    YEAR,
    CatalogName,
    Part,
)


@dataclass(frozen=True, slots=True)
class Match:
    name: CatalogName
    core: int  # distinct parts the shopper wrote
    shared: int  # all parts the shopper wrote
    left: int  # distinct parts of the name the shopper did not write (0: exact)
    start: int  # position in the question
    end: int


def _inches(part: Part, following: Part | None) -> bool:
    return part.quantity and (
        "in" in part.word or (following is not None and following.text in ("inch", "inches", "in"))
    )


def _sizes(parts: Sequence[Part]) -> set[str]:
    pairs = zip(parts, [*parts[1:], None], strict=True)
    return {p.text for p, following in pairs if p.first and _inches(p, following)}


def _goes_on(
    asked: Sequence[Part],
    end: int,
    name: CatalogName,
    numbered: bool,
    vocabulary: frozenset[str],
) -> int | None:
    """Parts after the run that make the shopper's product more specific: how many the name also
    has, or None when it lacks one, so that another model is meant."""
    have = {p.text for p in name.parts}
    starts = {p.text for p in name.parts if p.chunk}
    variants = {p.text for p in name.parts if p.core or p.brand}
    sizes = _sizes(name.parts)
    extra = 0
    index = end
    if end < len(asked) and asked[end - 1].text in COUNTED and asked[end].text.isdigit():
        return None  # "Gen 4", "Wi-Fi 6": the name goes on with another number
    while index < len(asked):
        part = asked[index]
        if part.word in NOT_SOLD and part.text not in have:
            return None  # "iPhone 15 cases"
        following = asked[index + 1] if index + 1 < len(asked) else None
        if not part.first:
            if index != end and not extra:
                break
            if index == end or part.text not in have:  # the run would have covered it
                return None
            extra += 1
        elif _inches(part, following):  # "14-inch (M3)": the size, then what follows it
            if sizes and part.text not in sizes:
                return None
            index += 1
            while index < len(asked) and (
                not asked[index].first or asked[index].text in ("inch", "inches", "in")
            ):
                index += 1
            continue
        elif part.text in ("gen", "generation") and following and following.text.isdigit():
            if part.text in have and following.text not in have:
                return None
            index += 2
            continue
        elif part.quantity or NEUTRAL_CODE.fullmatch(part.word):
            break
        else:
            coded = any(c.isdigit() for c in part.word)
            number = part.word.isdigit() and (len(part.word) < 4 or YEAR.fullmatch(part.word))
            letter = len(part.word) == 1 and part.word.isalpha() and part.word not in ("a", "i")
            other = len(part.text) >= 4 and part.word in vocabulary and part.word not in PLAIN
            named = letter or part.text in VARIANTS or other
            if not named and not (coded and not (numbered and number)):
                break
            if part.text not in (variants if part.text in VARIANTS else starts):
                return None
            extra += 1
        index += 1
    return extra


def _cut(asked: Sequence[Part], end: int, name: CatalogName, after: int) -> bool:
    """The shopper's code ends inside a longer one of the name: "7950X" is not "7950X3D"."""
    whole = end >= len(asked) or asked[end].first
    inside = after < len(name.parts) and not name.parts[after].first
    return whole and inside and not name.parts[after].quantity  # "MacBook Pro 16" is "16-inch"


def _foreign(
    asked: Sequence[Part], start: int, name: CatalogName, vocabulary: frozenset[str]
) -> bool:
    """The words just before the run name something else: "iPhone 15" before "Pro Max"."""
    have = {p.text for p in name.parts}
    for part in reversed(asked[max(0, start - 4) : start]):
        if part.word in QUESTION or part.word in JOINING or part.word == ",":
            return False
        if part.quantity or part.word in GENERIC:
            continue
        pieces = PART.findall(part.word)
        unknown = [p for p in pieces if p not in have]
        return any(p in vocabulary or p.isdigit() for p in unknown)
    return False


def _run(asked: Sequence[Part], name: CatalogName, i: int, j: int) -> int:
    size = 0
    while (
        i + size < len(asked)
        and j + size < len(name.parts)
        and asked[i + size].text == name.parts[j + size].text
    ):
        size += 1
    return size


def _accepted(run: Sequence[Part], asked: Sequence[Part], name: CatalogName, j: int) -> bool:
    """Is this run enough to say that the shopper names this product?"""
    core = [p for p in run if p.core]
    total = sum(p.core for p in name.parts)
    if not total:  # "Google 30W USB-C Charger": nothing distinct, so all of it
        return len(run) == len(name.parts)
    if not core:
        return False
    leading = next(p for p in name.parts if p.core)  # "Flip 7": there it is the product line
    wording = [
        p
        for p in run
        if (p.core or p.brand) and p.text.isalpha() and (p is leading or p.text not in VARIANTS)
    ]
    number = any(
        p.core and p.text.isdigit() and not a.quantity and (len(p.text) > 1 or not p.first)
        for p, a in zip(run, asked, strict=True)
        if not FEATURE_CODE.fullmatch(a.word)
    )
    if number and wording:  # "RTX 5090", "S24", "XPS 13"
        return True
    if len(core) == total and wording and len(run) >= 2:  # the whole distinct name
        return True
    begins = all(p.brand for p in name.parts[:j])  # "MacBook Air", "AirPods Pro": a family
    telling = [a for p, a in zip(run, asked, strict=True) if p.core]
    telling = [a for a in telling if not FEATURE_CODE.fullmatch(a.word)]  # not "core i7"
    return begins and len(telling) >= 2 and bool(wording)


def match_name(
    asked: Sequence[Part],
    where: dict[str, list[int]],
    name: CatalogName,
    vocabulary: frozenset[str],
) -> Match | bool:
    """The best match with this name; True when it is a near miss (another model); else False."""
    best: Match | None = None
    near = False
    total = sum(p.core for p in name.parts)
    for j, part in enumerate(name.parts):
        for i in where.get(part.text, ()):
            if not asked[i].first:
                continue  # inside another code: "OLED77C5" is not "OLED65C5"
            if not part.chunk and asked[i].text.isdigit():
                continue  # "Xperia 2" is not "Xperia XZ2"
            if i and j and asked[i - 1].text == name.parts[j - 1].text:
                continue  # part of a longer run
            size = _run(asked, name, i, j)
            run = name.parts[j : j + size]
            core = sum(p.core for p in run)
            if not core and total:
                continue
            numbered = any(p.text.isdigit() and p.core for p in run)
            extra = _goes_on(asked, i + size, name, numbered, vocabulary)
            foreign = _foreign(asked, i, name, vocabulary)
            if extra is None or foreign or _cut(asked, i + size, name, j + size):
                begins = all(p.brand for p in name.parts[:j])
                distinct = any(p.core and len(p.text) >= 3 and p.text.isalpha() for p in run)
                pairs = zip(run, asked[i : i + size], strict=True)
                telling = sum(p.core and not FEATURE_CODE.fullmatch(a.word) for p, a in pairs)
                edge = asked[i + size - 1 : i + size + 1]
                generic = foreign or any(CHIP.fullmatch(p.word) for p in edge)  # "core i7"
                if extra is not None and not foreign and not numbered:
                    continue  # "OLED TV" is not a misspelled "OLED65C5"
                near = near or (not generic and ((begins and distinct) or telling >= 2))
                continue
            begins = all(p.brand for p in name.parts[:j])
            worded = run[0].text.isalpha() and len(run[0].text) >= 3
            coded = extra and begins and worded  # "Slate V2": the rest of its name follows
            if not coded and not _accepted(run, asked[i : i + size], name, j):
                continue
            have = core + sum(
                1 for p in asked[i + size : i + size + extra] if any(
                    n.core and n.text == p.text for n in name.parts[j + size :]
                )
            )  # fmt: skip
            end = i + size + extra
            typed = end < len(asked) and asked[end].word in GENERIC  # "737 charger", not its bank
            shared = size + extra + (typed and asked[end].text in {p.text for p in name.parts})
            found = Match(name, have, shared, max(0, total - have), i, end)
            if best is None or (found.core, found.shared) > (best.core, best.shared):
                best = found
    return best if best is not None else near
