"""Wikidata items -> verified processors, graphics cards, phones and controllers (SHOP-128).

Only statements that can mean one thing are used: a single best-rank value with the expected
unit. "Clock frequency" (base or boost?), "storage capacity" of a phone (which variant?) and
"inception" (announced or sold?) are left out. Item labels must follow the public name of a
product line; mobile variants, series and engineering names are skipped.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping
from datetime import date
from decimal import Decimal

from app.integrations.product_data.realworld.compose import (
    MIN_FACTS,
    Candidate,
    article,
    external_id,
    fact,
    plain,
)
from app.integrations.product_data.realworld.manifest import Fact, Source, VerifiedProduct
from app.integrations.product_data.realworld.sources.wikidata import Item

SOURCE_NAME = "Wikidata (CC0)"
CLASSES = {
    "processors": "Q122967152",
    "graphics-cards": "Q122760264",
    "smartphones": "Q19723451",
    "controllers": "Q135911675",
}
WATT, GRAM, MILLIAMPERE_HOUR = "Q25236", "Q41803", "Q3858002"
GIGABYTE, GIBIBYTE = "Q79738", "Q79765"
IMAGE = "P18"
RELEASED = ("P577", "P5204")  # publication date, commercialization date
LABEL_PROPERTIES = {"processors": ("P1041",), "smartphones": ("P306",), "controllers": ("P400",)}
Names = Mapping[str, str]  # item ID -> label

# (pattern whose first group is the model, brand); the first match wins.
LINES: dict[str, tuple[tuple[re.Pattern[str], str], ...]] = {
    "processors": (
        (re.compile(r"(?:Intel )?(Core i[3579]-(?:[6-9]\d{3}|1\d{4})(?:KF|KS|K|F|T)?)"), "Intel"),
        (re.compile(r"(?:Intel )?(Core Ultra [579] \d{3}(?:KF|K|F|T)?)"), "Intel"),
        (re.compile(r"(?:AMD )?(Ryzen [3579] \d{4}(?:X3D|XT|X|GE|G|F)?)"), "AMD"),
        (re.compile(r"(?:AMD )?(Ryzen Threadripper(?: Pro)? \d{4}W?X)"), "AMD"),
    ),
    "graphics-cards": (
        (
            re.compile(
                r"(?:NVIDIA )?(?:GeForce )?((?:GTX|RTX) \d{3,4}(?: Ti)?(?: Super)?(?: \d+ ?GB)?)",
                re.IGNORECASE,
            ),
            "NVIDIA",
        ),
        (re.compile(r"(?:AMD )?(Radeon RX \d{3,4}(?: XTX| XT| GRE)?)"), "AMD"),
        (re.compile(r"(?:Intel )?(Arc [AB]\d{3})"), "Intel"),
    ),
    "smartphones": (
        (
            re.compile(r"(?:Samsung )?(Galaxy (?:S|Note|Z|A|M|J)\s?\w[\w+ ]{0,28})"),
            "Samsung",
        ),
        (re.compile(r"(?:Apple )?(iPhone (?:\d{1,2}|X|SE|XR|XS)[\w+() ]{0,20})"), "Apple"),
        (re.compile(r"(?:Sony )?(Xperia [\w+ ]{1,24})"), "Sony"),
        (re.compile(r"(?:Google )?(Pixel \d[\w ]{0,16})"), "Google"),
        (re.compile(r"(OnePlus (?:\d{1,2}|Nord|Open)[\w+ ]{0,16})"), "OnePlus"),
        (re.compile(r"(?:LG )?((?:G[2-8]|V[2-6]0|Velvet|Wing)[\w+ ]{0,14})"), "LG"),
        (re.compile(r"(?:Huawei )?((?:P\d0|Mate \d0|Nova \d)[\w+ ]{0,14})"), "Huawei"),
        (re.compile(r"(?:Xiaomi )?((?:Redmi|Poco|Mi|1[1-7]T?)\b[\w+ ]{0,24})"), "Xiaomi"),
        (re.compile(r"((?:ROG Phone|Zenfone) ?\d[\w+ ]{0,12})"), "ASUS"),
        (re.compile(r"(?:Motorola )?((?:Moto [GEZX]|Edge|Razr)[\w+() ]{0,20})"), "Motorola"),
        (re.compile(r"(Nokia \d(?:\.\d)?(?: \w+)?)"), "Nokia"),
        (re.compile(r"(HTC (?:One|U1[12]|10|Desire)[\w+ ]{0,16})"), "HTC"),
    ),
    "controllers": (
        (
            re.compile(r"(?:Logitech )((?:G\d|F\d|Driving|Extreme|Attack)[\w ]{0,40})"),
            "Logitech",
        ),
        (re.compile(r"((?:Joy-Con|Nintendo|GameCube|Wii)[\w -]{0,40})"), "Nintendo"),
        (re.compile(r"((?:DualShock|DualSense|Sixaxis)[\w ]{0,24})"), "Sony"),
        (re.compile(r"((?:Xbox)[\w ]{0,40})"), "Microsoft"),
        (re.compile(r"(Steam Controller)"), "Valve"),
    ),
}
SYSTEM_FAMILIES = ("Android", "iOS", "HarmonyOS", "EMUI", "MIUI")
PLAUSIBLE = {
    "battery_mah": (Decimal(1000), Decimal(10_000)),
    "weight_g": (Decimal(80), Decimal(400)),
}
# Known wrong or ambiguous at the source (reviewed 2026-12-22): figures of another variant, and a
# release year that precedes the announcement.
REFUSED = frozenset({("NVIDIA", "GeForce GTX 1060"), ("Motorola", "Moto G10")})
EARLIEST_YEAR = {"smartphones": 2016, "graphics-cards": 2014, "controllers": 2005}
WORDS = {
    "processors": "Processor",
    "graphics-cards": "Graphics Card",
    "smartphones": "Smartphone",
    "controllers": "Controller",
}


def public_name(kind: str, label: str) -> tuple[str, str] | None:
    """`(brand, model)` of a label that is a public product name, else None."""
    text = " ".join(label.replace("\u202f", " ").replace("\xa0", " ").split())
    for pattern, brand in LINES[kind]:
        if match := pattern.fullmatch(text):
            model = match.group(1).strip()
            if brand == "NVIDIA":
                model = f"GeForce {model}"
            return brand, model.removeprefix(f"{brand} ")
    return None


def _amount(item: Item, prop: str, *units: str) -> Decimal | None:
    values = item.quantities.get(prop, ())
    if len(values) != 1 or (units and values[0].unit not in units) or values[0].amount <= 0:
        return None
    return plain(values[0].amount)


def _measure(
    item: Item, prop: str, label: str, *units: str, note: str | None = None
) -> Fact | None:
    value = _amount(item, prop, *units)
    return None if value is None else fact(value, item.url(prop), f"{label}: {value:f}", note)


def _named(
    item: Item, prop: str, label: str, names: Names, *, several: bool = False
) -> Fact | None:
    found = [names[i] for i in item.ids.get(prop, ()) if i in names]
    if not found or len(found) != len(item.ids[prop]) or (len(found) > 1 and not several):
        return None
    text = ", ".join(sorted(found))
    return fact(text, item.url(prop), f"{label}: {text}") if len(text) <= 60 else None


def _released(item: Item) -> tuple[Fact, date] | None:
    for prop in RELEASED:
        days = item.dates.get(prop, ())
        if len(days) == 1:
            day = days[0]
            return fact(str(day.year), item.url(prop), f"release date: {day.isoformat()}"), day
    return None


def _processor(item: Item, names: Names) -> dict[str, Fact | None]:
    intel = item.label.startswith(("Intel", "Core"))  # its figures mix base and turbo power
    return {
        "cores": _measure(item, "P1141", "number of processor cores"),
        "threads": _measure(item, "P7443", "number of processor threads"),
        "socket": _named(item, "P1041", "socket supported", names),
        "tdp_w": None if intel else _measure(item, "P2229", "thermal design power, watt", WATT),
    }


def _graphics(item: Item, names: Names) -> dict[str, Fact | None]:
    return {
        "shading_units": _measure(item, "P13251", "number of shading units"),
        "tdp_w": _measure(item, "P2229", "thermal design power, watt", WATT),
        "memory_gb": _measure(
            item, "P2928", "storage capacity, GB", GIGABYTE, GIBIBYTE, note="Graphics memory"
        ),
    }


def _system(item: Item, names: Names) -> Fact | None:
    """The family only: a version may be the one at launch or a later update."""
    stated = _named(item, "P306", "operating system", names)
    if stated is None:
        return None
    family = next((name for name in SYSTEM_FAMILIES if name in str(stated.value)), None)
    return None if family is None else fact(family, stated.source_url, stated.quote)


def _phone(item: Item, names: Names) -> dict[str, Fact | None]:
    facts = {
        "os": _system(item, names),
        "battery_mah": _measure(item, "P4140", "energy storage capacity, mAh", MILLIAMPERE_HOUR),
        "weight_g": _measure(item, "P2067", "mass, gram", GRAM),
    }
    return {key: f for key, f in facts.items() if f is not None and _plausible(key, f.value)}


def _plausible(key: str, value: object) -> bool:
    """An impossible figure is a data entry error at the source (6 for 6 Ah), not a fact."""
    low, high = PLAUSIBLE.get(key, (Decimal(0), Decimal("Infinity")))
    return not isinstance(value, Decimal) or low <= value <= high


def _controller(item: Item, names: Names) -> dict[str, Fact | None]:
    return {"platform": _named(item, "P400", "platform", names, several=True)}


READERS: dict[str, Callable[[Item, Names], dict[str, Fact | None]]] = {
    "processors": _processor,
    "graphics-cards": _graphics,
    "smartphones": _phone,
    "controllers": _controller,
}
PHRASES: tuple[tuple[str, str], ...] = (
    ("cores", "{} cores"),
    ("threads", "{} threads"),
    ("socket", "the {} socket"),
    ("shading_units", "{} shading units"),
    ("memory_gb", "{} GB of memory"),
    ("tdp_w", "a {} W thermal design power"),
    ("os", "{}"),
    ("battery_mah", "a {} mAh battery"),
    ("weight_g", "a weight of {} g"),
)


def _describe(kind: str, brand: str, facts: Mapping[str, Fact]) -> str:
    word = WORDS[kind].lower()
    parts = [
        phrase.format(f"{v:f}" if isinstance(v := facts[key].value, Decimal) else v)
        for key, phrase in PHRASES
        if key in facts
    ]
    text = " and ".join([", ".join(parts[:-1]), parts[-1]] if len(parts) > 1 else parts)
    sentence = f"{article(brand).capitalize()} {brand} {word}" + (f" with {text}" if text else "")
    if "platform" in facts:
        sentence += f" for {facts['platform'].value}"
    year = f", released in {facts['release_year'].value}" if "release_year" in facts else ""
    return f"{sentence}{year}."


def label_ids(kind: str, items: Iterable[Item]) -> set[str]:
    """Items whose labels `compose` needs (sockets, operating systems, platforms)."""
    return {
        i for item in items for p in LABEL_PROPERTIES.get(kind, ()) for i in item.ids.get(p, ())
    }


def compose(kind: str, items: Iterable[Item], names: Names, verified_on: date) -> list[Candidate]:
    """One candidate per public model name; of two items with one name the richer one is used."""
    best: dict[str, Candidate] = {}
    for item in items:
        named = public_name(kind, item.label)
        if named is None or named in REFUSED:
            continue
        brand, model = named
        facts = {k: f for k, f in READERS[kind](item, names).items() if f is not None}
        day = date.min
        if (released := _released(item)) is not None:
            facts["release_year"], day = released
        if day == date.min and kind == "smartphones":
            continue  # an undated phone may be decades old
        if len(facts) < MIN_FACTS or (day != date.min and day.year < EARLIEST_YEAR.get(kind, 0)):
            continue
        images = item.texts.get(IMAGE, ())
        word = WORDS[kind]
        name = f"{brand} {model}"
        product = VerifiedProduct(
            external_id=external_id(brand, model),
            brand=brand,
            model=model,
            name=name if word.casefold() in name.casefold() else f"{name} {word}",
            category=kind,
            description=_describe(kind, brand, facts),
            source=Source(name=SOURCE_NAME, url=item.url(), verified_on=verified_on),
            specs=facts,
        )
        known = best.get(product.external_id)
        if known is None or len(product.specs) > len(known.product.specs):
            best[product.external_id] = Candidate(product, day, images[0] if images else None)
    return list(best.values())
