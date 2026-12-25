"""The catalog's product names, indexed by the words that can point at them.

Built once per state of the catalog (`name_index`), off the event loop. A lookup follows the
index, so its cost does not grow with a scan of the catalog; `compared` counts the products
examined one by one.
"""

from __future__ import annotations

import asyncio
import heapq
import re
from collections.abc import Awaitable, Callable, Sequence

from app.modules.ai.brands import OTHER_BRANDS, PRODUCT_LINES
from app.modules.ai.compare_names import EDGE, TALK, Word
from app.modules.ai.fallback import PRODUCT_NOUNS
from app.modules.ai.gateway import ProductName
from app.modules.ai.leftovers import USES
from app.modules.ai.tools.mapping import clean

MAKERS = frozenset(b.lower() for b in OTHER_BRANDS) | frozenset(PRODUCT_LINES)
# right after a full name, these ask for another model of it
_VARIANT = re.compile(
    r"\d+(?:gb|tb|hz|inch|in|w)?|pro|max|plus|mini|lite|ultra|se|air|gen|mk\d*|ii+"
)
SHOWN_CHOICES = 3  # names listed when the words fit several products
MAX_TOKENS = 64  # of one stretch of words
_NOTHING: frozenset[int] = frozenset()


def name_tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def _add(table: dict[str, int | set[int]], key: str, number: int) -> None:
    """A key of one product holds its number alone: a large catalog then allocates few
    containers, and the garbage collector does not stop the event loop for long."""
    held = table.setdefault(key, number)
    if isinstance(held, set):
        held.add(number)
    elif held != number:
        table[key] = {held, number}


def _singular(token: str) -> str:
    return token.removesuffix("s") if token.isalpha() else token  # "14s" is not "14"


def _numbers(held: int | set[int] | None) -> set[int] | frozenset[int]:
    if held is None:
        return _NOTHING
    return held if isinstance(held, set) else frozenset((held,))


class NameIndex:
    def __init__(self, products: Sequence[ProductName], *, complete: bool = True) -> None:
        self.complete = complete  # False: more products exist, so none is "not found"
        self.compared = 0
        self.products: list[ProductName] = []
        self.postings: dict[str, int | set[int]] = {}
        self._by_name: dict[str, int] = {}
        self._by_words: dict[str, int | set[int]] = {}  # the name's words, in any order
        self._longest = 0
        self._number: dict[str, int] = {}
        maker: dict[str, str] = {}  # word -> the one brand using it, "" for several
        for number, raw in enumerate(products):
            # names reach replies, so they are cleaned like every tool output
            product = ProductName(raw.slug, clean(raw.name), clean(raw.brand))
            self.products.append(product)
            self._number[product.slug] = number
            own = name_tokens(product.name)
            words = name_tokens(product.brand) + own
            for size in (1, 2, 3):
                for i in range(len(words) - size + 1):
                    _add(self.postings, "".join(words[i : i + size]), number)
            for word in words:
                if maker.setdefault(word, product.brand) != product.brand:
                    maker[word] = ""
            self._by_name.setdefault(" ".join(own), number)
            _add(self._by_words, " ".join(sorted(set(own))), number)
            self._longest = max(self._longest, len(own))
        self.vocabulary = self.postings.keys()
        brands = {t for p in self.products for t in name_tokens(p.brand)}
        self.brands = brands | MAKERS
        # words only one brand uses ("strider"): they say which products are meant
        self.series = {word for word, brand in maker.items() if brand}

    def has(self, word: Word) -> bool:
        tokens = name_tokens(word.low)[:MAX_TOKENS]
        joined = "".join(tokens)
        return (
            _singular(joined) in self.postings
            or joined in self.postings
            or (bool(tokens) and all(t in self.postings for t in tokens))
        )

    def _holding(self, word: Word) -> set[int] | frozenset[int]:
        """The products whose brand and name hold the word. The result must not be changed."""
        tokens = name_tokens(word.low)[:MAX_TOKENS]
        joined = "".join(tokens)
        found = [
            _numbers(self.postings[form])
            for form in {joined, _singular(joined)}
            if form in self.postings
        ]
        if len(tokens) > 1 and all(t in self.postings for t in tokens):
            sets = [_numbers(self.postings[t]) for t in tokens]
            found.append(set(sets[0]).intersection(*sets[1:]))
        if len(found) == 1:
            return found[0]
        return set().union(*found) if found else _NOTHING

    def _all_of(self, words: Sequence[Word]) -> set[int] | frozenset[int]:
        sets = sorted((self._holding(w) for w in words), key=len)
        if not sets or not sets[0]:
            return _NOTHING
        return set(sets[0]).intersection(*sets[1:])

    def fitting(self, words: Sequence[Word]) -> list[ProductName]:
        """Products whose brand and name hold every word (product types and talk may be extra):
        one, or the first few of several."""
        found = self._all_of(words)
        rest = [w for w in words if not (w.generic or w.low in EDGE | TALK | USES)]
        if not found and rest and len(rest) < len(words):
            found = self._all_of(rest)
        said = " ".join(sorted({t for w in words for t in name_tokens(w.low)}))
        exact = [n for n in _numbers(self._by_words.get(said)) if n in found]
        numbers = exact if len(exact) == 1 else heapq.nsmallest(SHOWN_CHOICES, found)
        self.compared += len(numbers)
        return [self.products[n] for n in numbers]

    def contained(self, words: Sequence[Word]) -> list[ProductName]:
        """Full product names written inside the words ("X n Y", "X gracias"). Words around
        them are talk, unless they ask for something else: another model ("X 2") or brand."""
        tokens = [t for w in words for t in name_tokens(w.low)][:MAX_TOKENS]
        written: dict[str, int] = {}  # name -> product, in the order written
        for start in range(len(tokens)):
            for end in range(start + 1, min(start + self._longest, len(tokens)) + 1):
                key = " ".join(tokens[start:end])
                if key in self._by_name:
                    written.setdefault(key, self._by_name[key])
        self.compared += len(written)
        rest = f" {' '.join(tokens)} "
        for name in written:
            rest = rest.replace(f" {name} ", " | ")
        after = [chunk.split()[:1] for chunk in rest.split("|")[1:]]
        other = any(
            _VARIANT.fullmatch(t) and not (t == "plus" and len(written) > 1)
            for head in after
            for t in head
        )
        wanted = re.sub(r" (?:no|not) [a-z0-9]+(?= )", " ", rest)
        if other or any(t in self.brands for t in wanted.split()):
            return []
        return [self.products[n] for n in written.values()]

    def held(self, word: Word, products: Sequence[ProductName]) -> bool:
        """Whether one of the products' brand or name holds the word."""
        holding = self._holding(word)
        return any(self._number[p.slug] in holding for p in products)

    def variant(self, word: Word, *, follows: bool) -> bool:
        """A word the matched name does not hold that asks for a different product: another
        name's word ("NVMe" of a SATA drive), or a number or model word right after it."""
        tokens = name_tokens(word.low)[:MAX_TOKENS]
        if follows and any(_VARIANT.fullmatch(t) for t in tokens):
            return True
        noun = word.low.rstrip("s") in PRODUCT_NOUNS or word.low in PRODUCT_NOUNS
        return not noun and self.has(word)

    def brand(self, word: Word) -> bool:
        return any(t in self.brands for t in name_tokens(word.low))

    def names(self, word: Word) -> bool:
        """A word that by itself points at a product: a brand or a series."""
        if self.brand(word):
            return True
        if word.low in EDGE | TALK | USES or word.generic:
            return False
        return any(t in self.series and not t.isdigit() for t in name_tokens(word.low))


_built: tuple[str, NameIndex] | None = None


async def name_index(
    version: str, load: Callable[[], Awaitable[tuple[Sequence[ProductName], bool]]]
) -> NameIndex:
    """The index of the catalog state `version` (content-based, so never stale)."""
    global _built
    if _built is None or _built[0] != version:
        names, complete = await load()
        index = await asyncio.to_thread(NameIndex, names, complete=complete)
        _built = (version, index)
    return _built[1]
