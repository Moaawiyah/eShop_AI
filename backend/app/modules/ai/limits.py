"""Price and brand limits in the shopper's own words (SHOP-128, `realworld` only).

The demo catalog's rules read a budget only. Genuine products also need "over $2000", "between
$300 and $400" and "not from Apple". A limit must never be read the wrong way round, so a lower
price needs a clear mark of money and no negation before it, and a brand list after "not" is
ruled out as a whole. Pure text rules, linear in the length of the message.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from app.modules.ai.intent import MAX_BUDGET_CENTS

MAX_EXCLUDED = 10
_AMOUNT = r"\d[\d,]{0,11}(?:\.\d{1,2})?"


def _price(name: str) -> str:
    return (
        rf"(?P<{name}m>\$\s?)?(?P<{name}>{_AMOUNT})(?P<{name}k>k)?(?![\d,.]*\d|\w)"
        rf"(?P<{name}w>\s?(?:dollars?|usd|bucks)\b)?"
    )


_BARE_END = r"(?=\s*(?:$|[.,;!?]|(?:and|but|or|for|with|please)\b))"
BETWEEN = re.compile(
    rf"\b(?:between|from)\s+{_price('a')}\s*(?:and|to|-|\u2013)\s*{_price('b')}(?P<end>{_BARE_END})?"
)
SPAN = re.compile(
    rf"\$\s?(?P<a>{_AMOUNT})(?P<ak>k)?\s?[-\u2013]\s?"
    rf"\$?(?P<b>{_AMOUNT})(?P<bk>k)?(?!\w)"
)
AT_LEAST = re.compile(
    r"\b(?P<cue>over|above|more than|at least|from|starting at|upwards of|not (?:under|below))\s+"
    rf"{_price('a')}(?P<end>{_BARE_END})?"
)
AT_MOST = re.compile(
    rf"\b(?:under|below|less than|up to|at most|over|above|more than)\s+{_price('a')}"
)
_NO = (
    r"\b(?:not|no|never|nothing|without|cannot|\w+n't|dont|cant|wont|shouldnt|couldnt|wouldnt"
    r"|refuse|avoid|unable|hate|stop|neither|nor)\b"
)
# About the price wherever it stands: "I'm not sure I want to spend more than $500".
NEGATED_SPENDING = re.compile(rf"{_NO}.*\b(?:spend|pay|cost|costs|go|going|exceed|budget)\b")
# Otherwise only in the same clause, and not "not sure what I need" or "not too heavy".
NEGATED = re.compile(
    r"(?!\b(?:not (?:sure|just|only|too(?! much| far))"
    rf"|(?:\w+n't|dont|not) (?:care|mind|know))\b){_NO}"
)
SENTENCE_END = re.compile(r"[.;!?]|\bbut\b")
# "Don't show me phones, tablets or laptops over $500": one "not" for the whole list.
NEGATED_LIST = re.compile(
    r"\b(?:don't|dont|do not|never|avoid|stop) (?:show|showing|list|give|recommend"
    r"|suggest|include)\b[^,]*,.*\bn?or\b"
)
TOO_MUCH = re.compile(
    r"^[^.;!?]{0,20}\b(?:too (?:much|expensive|high|pricey)|out of (?:my |our )?(?:budget|reach))\b"
)
CLEAR_CUES = frozenset(
    {"over", "above", "more than"}
)  # "from 2024" is a year, "at least 256" a size
MIN_BARE_PRICE = 100


def plain(text: str) -> str:
    return " ".join(text.lower().replace("\u2019", "'").split())


def _cents(match: re.Match[str], name: str) -> int:
    dollars, _, fraction = match[name].replace(",", "").partition(".")
    cents = int(dollars) * 100 + int((fraction or "0").ljust(2, "0")[:2])
    return min(cents * (1000 if match[f"{name}k"] else 1), MAX_BUDGET_CENTS)


def _is_money(match: re.Match[str], name: str) -> bool:
    if match[f"{name}m"] or match[f"{name}w"] or match[f"{name}k"]:
        return True
    value = int(match[name].replace(",", "").partition(".")[0])
    return match["end"] is not None and value >= MIN_BARE_PRICE and not 1990 <= value <= 2099


def _negated(text: str, start: int, end: int) -> bool:
    """A "not" about the price turns "more than $500" into a budget. One before a comma is about
    something else ("not OLED, over $500"), except in a list of what not to show."""
    sentence = SENTENCE_END.split(text[max(0, start - 100) : start])[-1]
    return any(
        (
            NEGATED_SPENDING.search(sentence),
            NEGATED.search(sentence.rpartition(",")[2]),
            NEGATED_LIST.search(sentence),
            TOO_MUCH.search(text[end : end + 40]),
        )
    )


def price_range(raw: str) -> tuple[int, int | None] | None:
    """`(minimum, maximum)` in cents when the shopper sets a lower price limit, else None."""
    text = plain(raw)
    for both in BETWEEN.finditer(text):
        marked = any(both[k] for k in ("am", "aw", "ak", "bm", "bw"))
        money = marked or (_is_money(both, "a") and _is_money(both, "b"))
        low, high = _cents(both, "a"), _cents(both, "b")
        if money and low < high and not text[: both.start()].endswith("not "):
            return low, high
    if (span := SPAN.search(text)) is not None and _cents(span, "a") < _cents(span, "b"):
        return _cents(span, "a"), _cents(span, "b")
    for least in AT_LEAST.finditer(text):
        clear = least["am"] or least["aw"] or least["cue"] in CLEAR_CUES
        if not clear or not _is_money(least, "a") or _negated(text, least.start(), least.end()):
            continue
        low = _cents(least, "a")
        return low, _maximum(text, low)
    return None


def _maximum(text: str, low: int) -> int | None:
    """The other side of "over $500 and under $700" or "over $500 but not over $700"."""
    for most in AT_MOST.finditer(text):
        upper_cue = most[0].startswith(("under", "below", "less", "up", "at"))
        if (upper_cue != _negated(text, most.start(), most.end())) and _cents(most, "a") > low:
            return _cents(most, "a")
    return None


# Between "not" and a brand: "I don't want to buy a ...", "not from the ...".
_FILL = (
    r"(?:(?:want|like|need|buy|get|see|be|is|use|trust|to|an?|any|from|by|made|the|with|for|fan|big|huge|of"
    r"|interested|in|really|another|more|anything|something|it|phones?)\s+){0,6}"
)
_NOT = (
    r"\b(?:not|no|non|without|except(?:\s+for)?|excluding|other than|(?:apart|aside) from|avoid"
    r"|anything but|neither|never|besides|hate|dislike|cannot|\w+n't|dont|cant|wont)[\s-]+"
)
# Brands that are also ordinary words count only with a capital letter and not in these uses.
COMMON_WORD_BRANDS = frozenset({"nothing", "sharp", "crucial", "beats", "meta", "valve"})
_ORDINARY_USE = r"(?!\s+(?:over|under|above|below|more|less|but|too|that|with|from|else|like)\b)"


# "I don't have an Apple phone" is about the shopper, not a wish.
OWNS = re.compile(
    r"\bI (?:don't|dont|do not|never) (?:have|own|owned|had)\b[^,.;!?]*", re.IGNORECASE
)
FINE = re.compile(r"\s+(?:is|are|would be|will do|works?)\b", re.IGNORECASE)


def brand_slug(brand: str) -> str:
    return "-".join(re.findall(r"[a-z0-9]+", brand.lower()))


def without_excluded_brands(raw: str, brands: Iterable[str]) -> str:
    """The text without "not from Vexel", whose "not" says nothing about a price after it."""
    one = "(?:" + "|".join(re.escape(b) for b in sorted(set(brands), key=len, reverse=True)) + ")"
    text = " ".join(raw.replace("\u2019", "'").split())
    return re.sub(rf"{_NOT}{_FILL}{one}(?!\w)", " , ", text, flags=re.IGNORECASE)


def brands_named(raw: str, brands: Iterable[str]) -> tuple[list[str], list[str]]:
    """Slugs of the brands the shopper asks for and of those they rule out ("not from Apple")."""
    text = OWNS.sub(" , ", " ".join(raw.replace("\u2019", "'").split()))
    lowered = text.lower()
    known = sorted({b for b in brands if b.lower() in lowered}, key=lambda b: (-len(b), b))
    present: dict[str, int] = {}
    for brand in known:
        common = brand.lower() in COMMON_WORD_BRANDS
        pattern = rf"(?<!\w){re.escape(brand)}(?!\w)" + (_ORDINARY_USE if common else "")
        if (match := re.search(pattern, text, 0 if common else re.IGNORECASE)) is not None:
            present[brand] = match.start()
    if not present:
        return [], []
    one = "(?:" + "|".join(re.escape(b) for b in known if b in present) + r")(?!\w)"
    kind = r"(?:\s+(?:phones?|laptops?|tvs?|tablets?|monitors?|products?|ones?))?"
    joined = rf"(?:{kind}\s*(?:,?\s*\b(?:or|nor|and)\s+|[/&]\s*)(?:(?:the|an?|any)\s+)?{one})"
    listed = rf"{one}(?:(?:\s*,\s*{one}){{1,20}}{joined}|{joined}{{0,20}})"
    excluded: list[str] = []
    for clause in re.finditer(rf"{_NOT}{_FILL}(?P<list>{listed})", text, re.IGNORECASE):
        names = re.findall(one, clause["list"], re.IGNORECASE)
        if FINE.match(text[clause.end() :]):  # "not Vexel, Arcwave and Orbit are fine"
            names = names[:1]
        excluded += [brand_slug(name) for name in names]
    excluded = list(dict.fromkeys(excluded))[:MAX_EXCLUDED]
    order = sorted(present, key=lambda b: present[b])
    return [s for b in order if (s := brand_slug(b)) not in excluded][:3], excluded
