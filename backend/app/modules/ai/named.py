"""Which genuine products does the shopper name? Pure text rules (SHOP-128, `realworld` only).

The verified catalog holds real models ("Sony WH-1000XM5"), so a question about one model must be
answered with that model, or with "not in this catalog", never with a similar product. The
question is compared with every catalog name (`identify`), so the answer does not depend on how
a search engine ranks near misses. Both sides are split into letter and number parts, which makes
"rtx5090", "RTX 5090" and "wh 1000xm6" the same as the maker's spelling.

A name matches on its longest run of shared parts. When the shopper goes on with something the
name does not have ("S24 Ultra", "Switch 2", "XM9"), it is another model and does not match.
Nothing here calls a model or states a fact.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from app.modules.ai.name_match import Match, match_name
from app.modules.ai.name_parts import (
    ACCESSORIES,
    ADJECTIVE_LINES,
    ALSO_EXCLUDED,
    CONTEXT_WORDS,
    EXCLUSION,
    FEATURE_CODE,
    GENERIC,
    INSIDE,
    MAX_PARTS,
    MODEL_CODE,
    NOT_A_MODEL_NUMBER,
    NOT_SOLD,
    ORDINARY_LINES,
    OTHER_TYPES,
    PLAIN,
    QUESTION,
    SAME_LINE,
    VARIANTS,
    CatalogName,
    Part,
    normal,
    split,
)

MAX_REPEATS = 4
MAX_RULED_OUT = 60


@dataclass(frozen=True, slots=True)
class Found:
    """`matches` for one named product, closest first; `missing`: an exact model was named that
    the catalog does not have."""

    matches: tuple[Match, ...] = ()
    missing: bool = False


def _names_a_code(asked: Sequence[Part]) -> bool:
    """An exact model is written that no catalog name explains ("WH-1000XM9", "AeroPhone 99")."""
    before = ""
    for part in asked:
        if not part.first:
            continue
        word = part.word
        if not part.quantity and not FEATURE_CODE.fullmatch(word):
            if word.isdigit():
                ignored = before in QUESTION | GENERIC | NOT_A_MODEL_NUMBER or before.isdigit()
                if before and not ignored:
                    return True
            elif MODEL_CODE.fullmatch(word):
                return True
        before = word
    return False


def _untold(match: Match, asked: Sequence[Part]) -> bool:
    """A numbered model whose name has a variant word that the shopper did not write."""
    told = {p.text for p in asked[match.start : match.end]}
    numbered = any(p.core and p.text.isdigit() and p.text in told for p in match.name.parts)
    lacks = any(p.core and p.text in VARIANTS and p.text not in told for p in match.name.parts)
    return numbered and lacks


def _best(asked: Sequence[Part], names: Iterable[CatalogName]) -> Found:
    where: dict[str, list[int]] = {}
    for index, part in enumerate(asked):
        found = where.setdefault(part.text, [])
        if len(found) < MAX_REPEATS:  # a word repeated all over names nothing new
            found.append(index)
    names = list(names)
    vocabulary = frozenset(p.text for n in names for p in n.parts if p.core or p.brand)
    results = [match_name(asked, where, name, vocabulary) for name in names]
    matches = [r for r in results if isinstance(r, Match)]
    if not matches:
        return Found(missing=any(r is True for r in results) or _names_a_code(asked))
    order = sorted(matches, key=lambda m: (-m.core, -m.shared, m.left, len(m.name.name)))
    top = order[0]
    if top.left and all(_untold(m, asked) for m in order if m.core == top.core):
        return Found(missing=True)  # "Strider 7" when there is only a "Strider 7 Pro"
    same = [m for m in order if m.core == top.core and m.start < top.end and m.end > top.start]
    return Found(tuple(same))


def inside_code(text: str) -> bool:
    """The shopper wants a product *with* an exact part ("a laptop with an RTX 4070")."""
    clause = INSIDE.search(normal(text))
    if clause is None:
        return False
    return _names_a_code([p for p, _ in split(clause[0])][:MAX_PARTS])


def is_exact(matches: Sequence[Match]) -> bool:
    """One product is meant: the only match, or one whose whole name was written and that no
    other match equals ("MacBook Air M3" exists in two sizes)."""
    if len(matches) == 1:
        return True
    first, second = matches[0], matches[1]
    tie = (first.core, first.shared, first.left) == (second.core, second.shared, second.left)
    return first.left == 0 and not tie


def identify(text: str, names: Sequence[CatalogName]) -> Found:
    """The product the question names."""
    wanted = INSIDE.sub(r"\1", normal(text))
    asked = [p for p, _ in split(wanted)][:MAX_PARTS]
    found = _best(asked, names)
    if found.matches and (other := _only_context(asked, found.matches[0])) is not None:
        return Found(missing=other in NOT_SOLD)
    return found


def _only_context(asked: Sequence[Part], match: Match) -> str | None:
    """The other product that is really wanted ("a case for my iPhone 15"), else None."""
    own = {p.text for p in match.name.parts}
    if match.end < len(asked) and asked[match.end].word in ACCESSORIES - own:
        return asked[match.end].word  # "iPhone 15 charger"
    before = asked[max(0, match.start - 12) : match.start]
    joined = next((i for i, p in enumerate(before) if p.word in CONTEXT_WORDS), None)
    if joined is None:
        return None
    others = (p.word for p in before[:joined] if p.word in OTHER_TYPES and p.word not in own)
    return next(others, None)


def product_line(
    text: str, names: Sequence[CatalogName], written: str | None = None
) -> tuple[str, list[str]] | None:
    """A line of products without a model ("the cheapest iPhone"): its name and its products.
    A line is the first distinct word of at least two names; `written` keeps the capitals."""
    lines: dict[str, list[CatalogName]] = {}
    for name in names:
        first = next((p for p in name.parts if p.core), None)
        if first is not None and first.text.isalpha() and len(first.text) >= 4:
            lines.setdefault(first.text, []).append(name)
    for part, _ in split(normal(text))[:MAX_PARTS]:
        for word in (part.text, part.text.removesuffix("s")):
            found = lines.get(word, [])
            if word in ORDINARY_LINES and not _written_as_line(word, written or text):
                continue
            if part.first and len(found) >= 2 and word not in PLAIN and word not in VARIANTS:
                label = re.search(rf"\b{word}\w*", found[0].name, re.IGNORECASE)
                return (label[0] if label else word), [n.slug for n in found]
    return None


def identify_all(
    text: str, names: Sequence[CatalogName], limit: int
) -> tuple[list[CatalogName], bool]:
    """Every product a comparison names, in the order written, and whether one is missing."""
    asked = [p for p, _ in split(SAME_LINE.sub(r"\1 \2 vs \1 \3", normal(text)))][:MAX_PARTS]
    found: list[Match] = []
    while len(found) < limit:
        result = _best(asked, names)
        if not result.matches:
            return [m.name for m in sorted(found, key=lambda m: m.start)], result.missing
        best = result.matches[0]
        found.append(best)
        known = {p.text for p in best.name.parts}
        blank = Part(",", ",", True)
        # What the name explains is done with, also words that repeat it further on.
        asked = [
            blank
            if best.start <= i < best.end or (p.text in known and i >= best.end and i < best.end + 8
                                              and not _starts_name(asked, i, best.end))
            else p
            for i, p in enumerate(asked)
        ]  # fmt: skip
    return [m.name for m in sorted(found, key=lambda m: m.start)], False


def ruled_out(text: str, names: Sequence[CatalogName]) -> tuple[list[str], str]:
    """Products the shopper does not want ("not the Strider 7", "not a Strider") and the
    question without those words."""
    lowered = normal(text)
    slugs: list[str] = []
    rest, position = "", 0
    for clause in list(EXCLUSION.finditer(lowered))[:3]:
        if clause.start() < position:
            continue
        excluded, end = _excluded(clause["what"], names), clause.end()
        if not excluded:
            continue
        while (also := ALSO_EXCLUDED.match(lowered, end)) is not None:
            more = _excluded(also["what"], names)
            if not more or len(excluded) > MAX_RULED_OUT:
                break
            excluded, end = excluded + more, also.end()
        slugs += excluded
        rest, position = rest + lowered[position : clause.start()] + " , ", end
    return list(dict.fromkeys(slugs)), rest + lowered[position:] if slugs else text


def _excluded(what: str, names: Sequence[CatalogName]) -> list[str]:
    asked = [p for p, _ in split(what)]
    matches = _best(asked, names).matches
    if matches and matches[0].start == 0:
        return [m.name.slug for m in (matches[:1] if is_exact(matches) else matches)]
    if not asked or len(asked[0].text) < 4 or any(p.text.isdigit() for p in asked):
        return []
    # A product line: the first distinct word of the names.
    word = asked[0].text
    return [n.slug for n in names if word == next((p.text for p in n.parts if p.core), None)]


def _written_as_line(word: str, written: str) -> bool:
    """Whether an ordinary word means the product line: "a Pixel", "pixel phones"."""
    if re.search(rf"\b{word.capitalize()}", written):
        return True
    if word in ADJECTIVE_LINES:
        return False
    kinds = r"(?:smart)?phones?|consoles?|laptops?|tablets?|routers?"
    limit = r"(?:under|below|over|between)\b"
    alone = rf"(?=\s*(?:$|[,.;!?])|\s+(?:for\b|{limit}))"
    wish = r"(?:cheap(?:est)?|best|latest|newest|new)"
    shop = r"(?:sell|have|buy|which)(?: the| an?)?"
    pattern = (
        rf"\b{word}s?\s+(?:{kinds}|{limit})|\b{wish}\s+{word}s?{alone}"
        rf"|\b{shop}\s+{word}s?(?:{alone}|(?=\s+(?:should|is|has)\b))"
    )
    return re.search(pattern, written, re.IGNORECASE) is not None


def _starts_name(asked: Sequence[Part], index: int, after: int) -> bool:
    """A joining word between the first name and this part: the next product begins there."""
    return any(p.word in ("and", "vs", "versus", "or", "with", "to") for p in asked[after:index])
