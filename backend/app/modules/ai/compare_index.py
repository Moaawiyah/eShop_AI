"""The catalog's product names, indexed by the words that can point at them."""

from __future__ import annotations

import re
from collections.abc import Sequence

from app.modules.ai.brands import OTHER_BRANDS, PRODUCT_LINES
from app.modules.ai.compare_names import EDGE, TALK, Word
from app.modules.ai.gateway import ProductName
from app.modules.ai.leftovers import USES

MAKERS = frozenset(b.lower() for b in OTHER_BRANDS) | frozenset(PRODUCT_LINES)
# right after a full name, these ask for another model of it
_VARIANT = re.compile(
    r"\d+(?:gb|tb|hz|inch|in|w)?|pro|max|plus|mini|lite|ultra|se|air|gen|mk\d*|ii+"
)


def name_tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


class NameIndex:
    def __init__(self, products: Sequence[ProductName]) -> None:
        self.forms: dict[ProductName, set[str]] = {}
        makers: dict[str, set[str]] = {}
        for product in products:
            words = name_tokens(f"{product.brand} {product.name}")
            self.forms[product] = {
                "".join(words[i : i + n]) for n in (1, 2, 3) for i in range(len(words) - n + 1)
            }
            for word in words:
                makers.setdefault(word, set()).add(product.brand)
        self.vocabulary = set().union(*self.forms.values()) if self.forms else set()
        brands = {t for p in products for t in name_tokens(p.brand)}
        self.brands = brands | MAKERS
        # words only one brand uses ("strider"): they say which products are meant
        self.series = {w for w, used in makers.items() if len(used) == 1}

    def has(self, word: Word, forms: set[str]) -> bool:
        tokens = name_tokens(word.low)
        return (
            "".join(tokens).removesuffix("s") in forms
            or "".join(tokens) in forms
            or (bool(tokens) and all(t in forms for t in tokens))
        )

    def fitting(self, words: Sequence[Word]) -> list[ProductName]:
        """Products whose brand and name hold every word; product types and talk may be extra."""
        found = [p for p, f in self.forms.items() if all(self.has(w, f) for w in words)]
        rest = [w for w in words if not (w.generic or w.low in EDGE | TALK | USES)]
        if not found and rest and len(rest) < len(words):
            found = [p for p, f in self.forms.items() if all(self.has(w, f) for w in rest)]
        said = {t for w in words for t in name_tokens(w.low)}
        exact = [p for p in found if set(name_tokens(p.name)) == said]
        return exact if len(exact) == 1 else found

    def contained(self, words: Sequence[Word]) -> list[ProductName]:
        """Full product names written inside the words ("X n Y", "X gracias"). Words around
        them are talk, unless they ask for something else: another model ("X 2") or brand."""
        tokens = [t for w in words for t in name_tokens(w.low)]
        said = " " + " ".join(tokens) + " "
        names = {p: " ".join(name_tokens(p.name)) for p in self.forms}
        at = {p: said.find(f" {name} ") for p, name in names.items()}
        written = sorted((p for p, i in at.items() if i >= 0), key=at.__getitem__)
        rest = said
        for product in written:
            rest = rest.replace(f" {names[product]} ", " | ")
        after = [chunk.split()[:1] for chunk in rest.split("|")[1:]]
        other = any(
            _VARIANT.fullmatch(t) and not (t == "plus" and len(written) > 1)
            for head in after
            for t in head
        )
        wanted = re.sub(r" (?:no|not) [a-z0-9]+(?= )", " ", rest)
        return [] if other or any(t in self.brands for t in wanted.split()) else written

    def brand(self, word: Word) -> bool:
        return any(t in self.brands for t in name_tokens(word.low))

    def names(self, word: Word) -> bool:
        """A word that by itself points at a product: a brand or a series."""
        if self.brand(word):
            return True
        if word.low in EDGE | TALK | USES or word.generic:
            return False
        return any(t in self.series and not t.isdigit() for t in name_tokens(word.low))
