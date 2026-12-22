"""Catalog names and questions split into comparable parts (SHOP-128, used by `named.py`).

Both are lowercased and cut into letter and number parts, so "rtx5090", "RTX 5090" and
"wh 1000xm6" read like the maker's spelling. A part of a name is `core` when it tells products
apart: not the brand, the type, an amount or a feature code. The word lists below decide that.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from functools import lru_cache

from app.modules.ai.resolve import FILLER
from app.modules.catalog.type_words import PRODUCT_LINES, TYPE_WORDS

MAX_PARTS = 120  # of the question; a longer message is not a product name
TOKEN = re.compile(r"[a-z0-9]+(?:[-.][a-z0-9]+)*")
PART = re.compile(r"[a-z]+|\d+")
BRACKETS = re.compile(r"\([^)]*\)")
MODEL_CODE = re.compile(r"(?=.*[a-z])(?=.*\d)[a-z0-9.-]{2,40}")
# Bounded digits and no restart inside a number: linear on hostile input ("1,1,1,...").
_AMOUNT = r"(?<![\d,.])\d[\d,.]{0,12}"
QUANTITY = re.compile(
    rf"\$\s?{_AMOUNT}k?"
    rf"|(?<![a-z]){_AMOUNT}[\s-]?(?:gb|tb|hz|ghz|mhz|mp|mah|wh|ms|kg|g|lbs?|inch(?:es)?|\""
    r"|in(?=\s+(?:tv|monitor|laptop|tablet|screen|display))"
    r"|w|watts?|hours?|hrs?|cores?|ports?|dollars?|usd|bucks|stars?|%)(?![a-z0-9])"
)
# Codes that describe a feature or a chip, not a product.
FEATURE_CODE = re.compile(
    r"(?:[2-8]k|[2-6]g|\d{3,4}p|ddr\d|wifi-?\d\w?|wi-fi-?\d\w?|usb-?\d.*|usb-c|3d|2in1|2-in-1|mp3"
    r"|m\.2|i[3579]|m[1-5]|ip\d\d|ipx\d|hdr\d+|20[012]\d)"
)
# "a laptop with an RTX 4070" asks for a laptop; what follows is a part of it.
INSIDE = re.compile(
    r"\b((?:laptop|notebook|computer|pc|desktop|phone|smartphone|tablet|console)s?)\s+"
    r"(?:with|that has|having|featuring|containing)\b.*",
    re.DOTALL,
)
# "Strider 7 vs 8" names two products of one line.
SAME_LINE = re.compile(r"\b([a-z]{3,20}) (\d{1,4}) (?:vs\.?|versus|or|and) (\d{1,4})\b(?![-.\w])")
EXCLUSION = re.compile(
    r"(?<!why )(?<!if )(?<!or )"
    r"(?:(?:(?<=, )|^)no|\b(?:not|except(?: for)?|other than|anything but|besides|instead of"
    r"|(?:do not|don't|dont) (?:want|like|need)))\s+"
    r"(?:(?:the|an?|my|another)\s+)?(?P<what>[a-z0-9][^,;.!?&]{1,60}?)"
    r"(?=$|\s?[,;.!?&]|\s(?:but|between|under|over|above|below|for|or|and|from|please)\b)"
)
# "... or the Galaxy S24" after a ruled-out product rules that one out too.
ALSO_EXCLUDED = re.compile(
    r"\s*(?:\b(?:or|nor|and)\s+|[/&]\s*|,\s*(?=[^,.;!?]{1,30}(?:,[^,.;!?]{1,30})?\s(?:or|nor)\s)"
    r"(?!(?:the|an?|but)\s))(?:(?:the|an?)\s+)?(?P<what>[a-z0-9][^,;.!?&]{1,60}?)"
    r"(?=$|\s?[,;.!?&]|\s(?:but|between|under|over|above|below|for|or|and|from|please)\b)"
)
COUNTED = frozenset({"gen", "generation", "fi", "wifi"})
YEAR = re.compile(r"20[012]\d")
# "a case for my iPhone 15": the product after the joining word is only what it is for.
CONTEXT_WORDS = frozenset({"for", "with", "to", "fit", "fits"})
NOT_SOLD = frozenset(
    {
        *("case", "cases", "cover", "covers", "protector", "protectors", "strap", "skin"),
        *("webcam", "microphone", "printer", "stylus"),
    }
)
OTHER_TYPES = NOT_SOLD | frozenset(
    {
        *("cable", "cables", "adapter", "charger", "chargers", "stand", "dock", "bank", "banks"),
        *("monitor", "monitors", "headphones", "headset", "earbuds", "keyboard", "mouse", "tv"),
        "screen",
        *("controller", "controllers", "speaker", "speakers", "laptop", "router", "ssd", "gpu"),
    }
)
# After a product name these ask for something else ("iPhone 15 charger").
ACCESSORIES = NOT_SOLD | frozenset(
    {
        "cable",
        "cables",
        "adapter",
        "charger",
        "chargers",
        "dock",
        "webcam",
        "controller",
        "controllers",
    }
)
# Product lines that are also ordinary words need a capital letter ("a Pixel", not "a pixel").
ORDINARY_LINES = frozenset(
    {
        *("pixel", "switch", "mate", "steam", "driving", "modern", "extreme", "fury", "adapter"),
        *("surface", "archer", "vengeance", "deco", "moto", "yoga"),
    }
)
# In lower case they count with a product word or as the whole wish ("pixel phones", "cheapest
# pixel"), never the adjectives ("a modern laptop").
ADJECTIVE_LINES = frozenset({"modern", "extreme", "driving", "adapter", "steam"})
CHIP = re.compile(r"i[3579]")
NEUTRAL_CODE = re.compile(r"[2-8]k|[2-6]g|\d{3,4}p")  # may follow any name ("S24 5G")
# A number after one of these words is a version, a limit or a count ("wifi 7", "top 5").
NOT_A_MODEL_NUMBER = frozenset(
    {
        *("wifi", "wi-fi", "fi", "usb", "bluetooth", "ddr", "pcie", "hdmi", "android", "windows"),
        *("ios", "core", "ryzen", "top", "first", "under", "over", "below", "above", "than"),
        *("least", "most", "to", "about", "around", "max", "maximum", "min", "minimum", "within"),
        *("of", "or", "and", "with", "rating", "budget", "between", "from"),
    }
)
VARIANTS = frozenset(
    {
        *("pro", "max", "ultra", "plus", "mini", "air", "fe", "ti", "super", "xt", "xtx", "xl"),
        *("ii", "iii", "iv", "vi", "vii"),
        *("evo", "qvo", "neo", "edge", "note", "elite"),
        *("lite", "se", "slim", "oled", "titan", "fold", "flip"),
    }
)
_TYPES = {word for words in TYPE_WORDS.values() for word in words.split()}
_DESCRIBING = {
    *("mice", "batteries", "wireless", "wired", "bluetooth", "noise", "canceling"),
    *("cancelling", "true", "mechanical", "esports", "model", "edition", "gen", "inch"),
}
GENERIC = frozenset(_TYPES | {f"{word}s" for word in _TYPES} | _DESCRIBING) - VARIANTS
QUESTION = FILLER | frozenset(
    {
        *("a", "an", "i", "me", "my", "your", "it", "its", "is", "do", "does", "did", "how"),
        *("much", "many", "cost", "costs", "price", "priced", "there", "any", "tell", "about"),
        *("of", "in", "on", "at", "to", "be", "have", "has", "sell", "carry", "got", "get"),
        *("buy", "stock", "available", "availability", "will", "would", "should", "could"),
        *("compare", "difference", "between", "versus", "vs", "or", "not", "from", "by", "as"),
        *("if", "when", "who", "where", "why", "cheapest", "affordable", "worth", "better"),
        *("great", "top", "nice", "come", "comes", "work", "works", "support", "supports"),
        *("give", "info", "information", "details", "specs", "spec", "specification"),
        *("specifications", "weight", "battery", "life", "gtin", "waterproof", "water"),
        *("resistant", "power", "charge", "catalog", "store", "shop", "product", "products"),
    }
)
# Words of names that shoppers also use freely, so they do not make another model.
_COLORS = {"black", "white", "silver", "blue", "green", "pink", "gold", "gray", "grey", "titanium"}
PLAIN = (
    QUESTION
    | GENERIC
    | NOT_A_MODEL_NUMBER
    | _COLORS
    | {"series", "smart", "stand", "work", "founders"}
)
JOINING = frozenset({"with", "in", "and", "for", "the", "of", "by", "a", "an", "to", "on"})


@dataclass(frozen=True, slots=True)
class Part:
    text: str
    word: str  # the word it belongs to
    first: bool  # it begins that word
    core: bool = False  # in a name: it makes the name distinct
    brand: bool = False
    quantity: bool = False  # inside an amount ("13-inch", "128 GB")
    chunk: bool = True  # it begins the word or what follows a hyphen in it


@dataclass(frozen=True, slots=True)
class CatalogName:
    slug: str
    name: str
    brand: str
    parts: tuple[Part, ...] = field(default=(), compare=False)

    @classmethod
    def of(cls, slug: str, name: str, brand: str) -> CatalogName:
        return cls(slug, name, brand, _cached_parts(name, brand))


def normal(text: str) -> str:
    lowered = re.sub(r"'s\b", "", text.lower().replace("\u2019", "'"))
    lowered = re.sub(r"(?<=\w)\+", " plus", lowered)
    for line, short in PRODUCT_LINES.items():
        lowered = re.sub(rf"\b{short}\b", line, lowered)
    return lowered


def spans(pattern: re.Pattern[str], text: str) -> list[tuple[int, int]]:
    return [m.span() for m in pattern.finditer(text)]


def split(text: str) -> list[tuple[Part, int]]:
    """Parts with the position of their word in the normalized `text`."""
    amounts = spans(QUANTITY, text)
    amount = 0  # both lists are in text order, so one pass is enough
    found: list[tuple[Part, int]] = []
    for token in TOKEN.finditer(text):
        while amount < len(amounts) and amounts[amount][1] <= token.start():
            amount += 1
        inside = amount < len(amounts) and amounts[amount][0] <= token.start()
        word = token.group()
        for piece in PART.finditer(word):
            first = piece.start() == 0
            chunk = first or word[piece.start() - 1] == "-"
            part = Part(piece.group(), word, first, quantity=inside, chunk=chunk)
            found.append((part, token.start()))
    return found


@lru_cache(maxsize=8192)  # names repeat in every question
def _cached_parts(name: str, brand: str) -> tuple[Part, ...]:
    return tuple(name_parts(name, brand))


def name_parts(name: str, brand: str) -> list[Part]:
    text = normal(name)
    brackets = spans(BRACKETS, text)
    brand_words = set(PART.findall(normal(brand)))
    parts: list[Part] = []
    previous = ""
    for part, position in split(text):
        is_brand = part.text in brand_words and len(parts) < len(brand_words)
        core = not (
            is_brand
            or part.quantity
            or part.word in GENERIC
            or part.word in JOINING
            or FEATURE_CODE.fullmatch(part.word)
            or (part.word.isdigit() and previous in ("wifi", "wi-fi", "ddr", "usb"))
            or any(low <= position < high for low, high in brackets)
        )
        parts.append(replace(part, core=core, brand=is_brand))
        previous = part.word
    return parts
