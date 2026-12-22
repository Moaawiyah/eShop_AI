"""ENERGY STAR rows -> verified monitors, televisions and computers (SHOP-128).

Rules that keep the result honest:
* rows of one model are merged and a value is used only when every row agrees (computers are
  listed once per tested configuration, so memory, storage, processor model, battery and touch
  screen, which buyers choose, are never taken);
* a UPC counts only when it is the model's single valid one and no other model lists it;
* one television per series and one computer per line and size: panel sizes of a television series
  and processor platforms of a computer line are not separate products;
* model names with wildcards or unclear text are skipped, not repaired;
* release years are not taken: some market dates of this source are implausible.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Sequence
from datetime import date
from decimal import Decimal

from app.integrations.product_data.gtin import is_valid_gtin
from app.integrations.product_data.realworld.compose import (
    MIN_FACTS,
    Candidate,
    article,
    external_id,
    fact,
    number,
)
from app.integrations.product_data.realworld.manifest import Fact, Source, VerifiedProduct
from app.integrations.product_data.realworld.sources.energy_star import Row, row_url

BRANDS = {
    name.casefold(): name
    for name in (
        *("Acer", "AOC", "ASUS", "BenQ", "Dell", "Hisense", "HP", "Lenovo", "LG", "MSI"),
        *("Philips", "Samsung", "ViewSonic"),
    )
}
SOURCE_NAME = "ENERGY STAR certified products (US EPA)"
MARKET = "United States"
EARLIEST = date(2021, 1, 1)
PANELS = ("QD-OLED", "OLED", "IPS", "AHVA", "PLS", "VA", "TN")
SYSTEMS = ("Windows 11", "Windows 10", "Chrome OS", "Ubuntu")
CLEAR_MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9 .+/-]{2,58}[A-Za-z0-9+]")
INTERNAL_CODE = re.compile(
    r"[A-Z]\d{5}[A-Z0-9]*|(Cubi|PRO DP\d*) B[0-9A-F]{3}|VS\d{5}|HS[A-Z]-\w+(-\w+)?"
)
NOISE = re.compile(r"\(?\bENERGY STAR\b\)?|[®™]|\bNext Gen AI PC\b", re.IGNORECASE)
MARKETING = r"\s+(Next[- ]Gen AI|Notebook AI|Laptop AI)\b"
# Codes that name the processor platform of one computer line: `14IPH11`, `DS14270`, `PW516265`.
LENOVO_PLATFORM = re.compile(r"(\d{2})[A-Z]{3}\d{1,2}[A-Z]?$")
DELL_PLATFORM = re.compile(r"\s+[A-Z]{1,3}\d{5,6}$")
TV_SERIES = (
    re.compile(r"(?P<size>\d{2,3})(?P<series>QNED\d{2}[A-Z])"),
    re.compile(r"OLED(?P<size>\d{2,3})(?P<series>[A-Z]\d)"),
    re.compile(r"[QU]N(?P<size>\d{2,3})(?P<series>[A-Z]{1,3}\d{2,4}[A-Z])"),
)
LAPTOP_LINES = re.compile(
    r"ThinkPad|IdeaPad|Yoga|Legion|LOQ|ThinkBook|EliteBook|ProBook|ZBook|OmniBook|Pavilion|Victus"
    r"|OMEN|Envy|Fortis|Chromebook|Inspiron|Latitude|XPS|Precision|Vostro|Alienware|Dell (?:Pro|\d)"
    r"|Aspire|Swift|Predator|Nitro|TravelMate|Spin|Modern|Prestige|Stealth|Raider|Katana|Cyborg"
    r"|Zenbook|Vivobook|ExpertBook|ROG|TUF|EliteDragonfly|HP \d{2}|Lenovo V\d",
    re.IGNORECASE,
)
DESKTOP_LINES = re.compile(
    r"ThinkCentre|IdeaCentre|ThinkStation|Legion|LOQ|Yoga|EliteDesk|ProDesk|EliteOne|ProOne|Elite "
    r"|Pro |OmniDesk|OmniStudio|Pavilion|Victus|OMEN|Envy|Z\d|OptiPlex|Inspiron|XPS|Precision"
    r"|Alienware|Vostro|Veriton|Aspire|Predator|Nitro|NUC|ExpertCenter|ROG|Cubi|PRO |MAG|MPG",
)
LAPTOP_TYPES = {"Notebook", "Two-In-One Notebook", "Mobile Workstation"}
DESKTOP_TYPES = {"Desktop", "Integrated Desktop", "Workstation"}
Namer = Callable[[Row, str], str | None]


def _clean(text: str, brand: str) -> str | None:
    """The model without marketing noise and brand prefix; None when it is not one clear model."""
    text = " ".join(NOISE.sub(" ", text.rstrip("*")).split()).strip(" -")
    text = re.sub(rf"^{re.escape(brand)}\s+", "", text, flags=re.IGNORECASE)
    if INTERNAL_CODE.fullmatch(text) or not re.search(r"\d", text):
        return None
    return text if CLEAR_MODEL.fullmatch(text) else None


def monitor_model(row: Row, brand: str) -> str | None:
    name, code = row.get("model_name", ""), row.get("model_number", "")
    if brand in ("Acer", "ASUS", "LG"):
        chosen = code
    elif brand in ("MSI", "ViewSonic"):  # either column may hold an internal code
        public = r"(PRO|MAG|MPG|Modern) |V[AGPX]\d|TD\d|ID\d|XG\d"
        chosen = next((t for t in (name, code) if re.match(public, t)), "")
    else:
        chosen = name
    chosen = re.sub(r"\s+Monitor\b.*$", "", chosen, flags=re.IGNORECASE)
    return _clean(chosen, brand)


def television_model(row: Row, brand: str) -> str | None:
    return _clean(row.get("model_number", ""), brand)


def computer_model(row: Row, brand: str) -> str | None:
    lines = LAPTOP_LINES if row.get("type") in LAPTOP_TYPES else DESKTOP_LINES
    for text in (row.get("model_name", ""), row.get("model_number", "")):
        if lines.search(text):
            text = re.sub(r"\s+(Notebook|Laptop|Desktop)?\s*PC\b.*$", "", NOISE.sub("", text))
            text = re.sub(r"\s+(Notebook|Laptop|Desktop)?( AI)?$", "", re.sub(MARKETING, "", text))
            if "Thin Client" not in text and (model := _clean(text, brand)) is not None:
                return model
    return None


def _agreed(rows: Sequence[Row], column: str) -> str | None:
    values = {(row.get(column) or "").strip() for row in rows}
    return values.pop() if len(values) == 1 and "" not in values else None


def _quoted(rows: Sequence[Row], *columns: str) -> str:
    return "; ".join(f"{c}: {rows[0][c]}" for c in columns)


def _available(rows: Sequence[Row]) -> date:
    days = [r["date_available_on_market"][:10] for r in rows if r.get("date_available_on_market")]
    return max((date.fromisoformat(d) for d in days), default=date.min)


def _display_facts(rows: Sequence[Row], url: str, size: str) -> dict[str, Fact]:
    facts: dict[str, Fact] = {}
    if (value := number(_agreed(rows, size))) is not None:
        facts["screen_size_in"] = fact(value, url, _quoted(rows, size))
    panel = _agreed(rows, "panel_type" if size == "screen_size_inches" else "display_type")
    words = re.split(r"[^A-Za-z-]+", panel or "")
    if found := next((p for p in PANELS if p in words), None):
        facts["panel_type"] = fact(found, url, f"panel type: {panel}")
    return facts


def monitor_facts(rows: Sequence[Row], url: str) -> dict[str, Fact]:
    facts = _display_facts(rows, url, "screen_size_inches")
    resolution = _agreed(rows, "native_resolution_pixels")
    if resolution and re.fullmatch(r"\d{3,5} x \d{3,5}", resolution):
        quote = _quoted(rows, "native_resolution_pixels")
        facts["resolution"] = fact(resolution, url, quote)
    if (light := number(_agreed(rows, "maximum_luminance_candelas"))) is not None:
        quote = _quoted(rows, "maximum_luminance_candelas")
        facts["brightness_cdm2"] = fact(light, url, quote)
    if (power := _agreed(rows, "usb_c_with_power_delivery")) in ("Yes", "No"):
        quote = _quoted(rows, "usb_c_with_power_delivery")
        facts["usb_c_power_delivery"] = fact(power == "Yes", url, quote, "Yes/No field")
    return facts


def television_facts(rows: Sequence[Row], url: str) -> dict[str, Fact]:
    facts = _display_facts(rows, url, "diagonal_viewable_screen_size_inches")
    columns = ("native_horizontal_resolution_pixels", "native_vertical_resolution_pixels")
    width, height = (_agreed(rows, column) for column in columns)
    if width and height and width.isdigit() and height.isdigit():
        facts["resolution"] = fact(f"{width} x {height}", url, _quoted(rows, *columns))
    kind = _agreed(rows, "display_type")
    if "panel_type" not in facts and kind in ("LCD", "QD-LED (QLED)"):
        facts["panel_type"] = fact(
            "QLED" if "QLED" in kind else "LCD", url, f"display type: {kind}"
        )
    return facts


def computer_facts(rows: Sequence[Row], url: str) -> dict[str, Fact]:
    facts: dict[str, Fact] = {}
    laptop = rows[0].get("type") in LAPTOP_TYPES
    column = "integrated_display_diagonal_screen_size_in"
    if laptop and (size := number(_agreed(rows, column))) is not None:
        facts["screen_size_in"] = fact(size, url, _quoted(rows, column))
    listed = [row.get("operating_system_name", "") for row in rows]
    if system := next((s for s in SYSTEMS if all(s in text for text in listed)), None):
        facts["os"] = fact(system, url, _quoted(rows, "operating_system_name"))
    maker = _agreed(rows, "processor_brand")
    if maker in ("Intel", "AMD", "Qualcomm", "MediaTek"):
        facts["cpu"] = fact(
            maker, url, _quoted(rows, "processor_brand"), "Maker only: processors vary by unit"
        )
    if not laptop and (kind := _agreed(rows, "type")):
        facts["form_factor"] = fact(kind, url, _quoted(rows, "type"))
    return facts


def _describe(kind: str, facts: dict[str, Fact]) -> str:
    """One plain sentence from the verified facts alone."""
    size = facts.get("screen_size_in")
    lead = f"{size.value:f}-inch {kind}" if size and isinstance(size.value, Decimal) else kind
    parts: list[str] = []
    if "resolution" in facts:
        panel = f" {facts['panel_type'].value}" if "panel_type" in facts else ""
        parts.append(f"a {facts['resolution'].value}{panel} panel")
    elif "panel_type" in facts:
        parts.append(f"{article(str(facts['panel_type'].value))} {facts['panel_type'].value} panel")
    if "brightness_cdm2" in facts:
        parts.append(f"a maximum brightness of {facts['brightness_cdm2'].value:f} cd/m²")
    if "usb_c_power_delivery" in facts and facts["usb_c_power_delivery"].value is True:
        parts.append("USB-C power delivery")
    if "cpu" in facts:
        parts.append(f"{article(str(facts['cpu'].value))} {facts['cpu'].value} processor")
    if "os" in facts:
        parts.append(str(facts["os"].value))
    text = " and ".join([", ".join(parts[:-1]), parts[-1]] if len(parts) > 1 else parts)
    sentence = f"{article(lead).capitalize()} {lead}" + (f" with {text}" if text else "")
    return sentence + ". ENERGY STAR lists it as a certified product."


def shared_upcs(rows: Iterable[Row], key: Callable[[Row], object]) -> Counter[str]:
    """How many different models list each UPC (more than one: it identifies none of them)."""
    owners: dict[str, set[object]] = defaultdict(set)
    for row in rows:
        for upc in _upcs([row]):
            owners[upc].add(key(row))
    return Counter({upc: len(models) for upc, models in owners.items()})


def _upcs(rows: Sequence[Row]) -> set[str]:
    listed = {u.strip() for r in rows for u in re.split(r"[;,]", r.get("upc") or "")}
    return {u for u in listed if u.isdigit() and len(u) in (12, 13)}


KINDS: dict[str, tuple[Namer, Callable[[Sequence[Row], str], dict[str, Fact]]]] = {
    "displays": (monitor_model, monitor_facts),
    "televisions": (television_model, television_facts),
    "computers": (computer_model, computer_facts),
}


def _category(dataset: str, rows: Sequence[Row], facts: dict[str, Fact]) -> tuple[str, str]:
    """`(category slug, product word)`; only what the source itself distinguishes."""
    if dataset == "displays":
        return "monitors", "monitor"
    if dataset == "televisions":
        panel = facts.get("panel_type")
        return ("oled-tvs", "TV") if panel and "OLED" in str(panel.value) else ("led-tvs", "TV")
    if rows[0].get("type") in LAPTOP_TYPES:
        return "laptops", "laptop"
    all_in_one = rows[0].get("type") == "Integrated Desktop"
    return "desktop-computers", "all-in-one desktop" if all_in_one else "desktop computer"


def compose(dataset: str, rows: Iterable[Row], verified_on: date) -> list[Candidate]:
    """One candidate per distinct model of the supported brands sold in the United States."""
    namer, read_facts = KINDS[dataset]
    groups: dict[tuple[str, str], list[Row]] = defaultdict(list)
    names: dict[tuple[str, str], str] = {}
    everything = list(rows)
    shared = shared_upcs(everything, lambda r: (r.get("brand_name"), r.get("model_name")))
    allowed = {"displays": {"Monitor"}, "computers": LAPTOP_TYPES | DESKTOP_TYPES}.get(dataset)
    for row in everything:
        brand = BRANDS.get(row.get("brand_name", "").strip().casefold())
        kind = row.get("display_type") if dataset == "displays" else row.get("type")
        if (
            brand is None
            or (allowed and kind not in allowed)
            or MARKET not in row.get("markets", "")
        ):
            continue
        model = namer(row, brand)
        if model is not None:
            key = (brand, re.sub(r"[^a-z0-9+]", "", model.casefold()))
            groups[key].append(row)
            names.setdefault(key, model)
    found: list[Candidate] = []
    for key, group in groups.items():
        if _available(group) >= EARLIEST:
            facts = read_facts(group, row_url(dataset, group[0]))
            if len(facts) >= MIN_FACTS:
                upc = _own_upc(group, shared)
                product = _product(dataset, key[0], names[key], group, facts, upc, verified_on)
                found.append(Candidate(product, _available(group)))
    if dataset == "televisions":
        return one_per_series(found)
    return one_per_line(found) if dataset == "computers" else found


def one_per_line(candidates: Iterable[Candidate]) -> list[Candidate]:
    """One computer per line and size: the processor platforms of a line are not products."""
    best: dict[tuple[str, str], tuple[tuple[bool, int, str], Candidate]] = {}
    for item in candidates:
        model = item.product.model
        line = DELL_PLATFORM.sub("", model) if item.product.brand == "Dell" else model
        if item.product.brand == "Lenovo":
            line = LENOVO_PLATFORM.sub(r"\1", model)
        key = (item.product.brand, line.casefold())
        rank = (item.product.gtin is None, -item.newest.toordinal(), item.product.external_id)
        if key not in best or rank < best[key][0]:
            best[key] = (rank, item)
    return [item for _, item in best.values()]


def _own_upc(rows: Sequence[Row], shared: Counter[str]) -> str | None:
    listed = _upcs(rows)
    if len(listed) != 1:
        return None
    upc = listed.pop()
    return upc if shared[upc] == 1 and is_valid_gtin(upc) else None


def _product(
    dataset: str,
    brand: str,
    model: str,
    rows: Sequence[Row],
    facts: dict[str, Fact],
    upc: str | None,
    verified_on: date,
) -> VerifiedProduct:
    category, kind = _category(dataset, rows, facts)
    word = kind if kind == "TV" else kind.title()
    if word.casefold() in model.casefold() or "Chromebook" in model:
        word = ""
    return VerifiedProduct(
        external_id=external_id(brand, model),
        brand=brand,
        model=model,
        name=f"{brand} {model} {word}".strip(),
        category=category,
        description=_describe(kind, facts),
        source=Source(name=SOURCE_NAME, url=row_url(dataset, rows[0]), verified_on=verified_on),
        specs=facts,
        gtin=upc,
    )


def one_per_series(candidates: Iterable[Candidate]) -> list[Candidate]:
    """One television per series: the one with a UPC, then the size nearest 65 inches."""
    best: dict[tuple[str, str], tuple[tuple[bool, int], Candidate]] = {}
    for item in candidates:
        model = item.product.model
        match = next((m for p in TV_SERIES if (m := p.match(model))), None)
        if match is None:
            continue
        rank = (item.product.gtin is None, abs(int(match["size"]) - 65))
        key = (item.product.brand, match["series"])
        if key not in best or rank < best[key][0]:
            best[key] = (rank, item)
    return [item for _, item in best.values()]
