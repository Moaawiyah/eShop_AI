"""Source rows become products without inventing anything (FR-IMP-026, FR-IMP-030)."""

from __future__ import annotations

from datetime import date
from typing import Any

from app.integrations.product_data.realworld.compose import article, balanced, external_id
from app.integrations.product_data.realworld.compose_energy_star import compose as from_rows
from app.integrations.product_data.realworld.compose_wikidata import compose as from_items
from app.integrations.product_data.realworld.compose_wikidata import label_ids, public_name
from app.integrations.product_data.realworld.sources.wikidata import Item, parse_item

TODAY = date(2026, 12, 22)


def display(**over: str) -> dict[str, str]:
    return {
        "pd_id": "1",
        "brand_name": "DELL",
        "model_name": "T2799X",
        "model_number": "T2799Xt",
        "display_type": "Monitor",
        "panel_type": "IPS LCD",
        "native_resolution_pixels": "2560 x 1440",
        "screen_size_inches": "27.0",
        "maximum_luminance_candelas": "350.0",
        "usb_c_with_power_delivery": "Yes",
        "date_available_on_market": "2024-05-01T00:00:00.000",
        "markets": "United States, Canada",
        "upc": "036000291452",
        **over,
    }


def test_a_display_row_becomes_a_sourced_monitor() -> None:
    (found,) = from_rows("displays", [display()], TODAY)
    product = found.product
    assert (product.brand, product.model, product.category) == ("Dell", "T2799X", "monitors")
    assert {k: str(f.value) for k, f in product.specs.items()} == {
        "screen_size_in": "27",
        "panel_type": "IPS",
        "resolution": "2560 x 1440",
        "brightness_cdm2": "350",
        "usb_c_power_delivery": "True",
    }
    assert all("pd_id=1" in f.source_url for f in product.specs.values())
    assert product.gtin == "036000291452"
    assert product.description.startswith("A 27-inch monitor with a 2560 x 1440 IPS panel")
    assert product.mpn is None


def test_rows_of_one_model_are_merged_and_disagreements_dropped() -> None:
    rows = [display(), display(pd_id="2", maximum_luminance_candelas="300.0")]
    (found,) = from_rows("displays", rows, TODAY)
    assert "brightness_cdm2" not in found.product.specs
    assert "resolution" in found.product.specs


def test_an_ambiguous_upc_identifies_nothing() -> None:
    two = display(upc="036000291452;012345678905")
    assert from_rows("displays", [two], TODAY)[0].product.gtin is None
    shared = [display(), display(pd_id="2", model_name="T3299X", model_number="T3299Xt")]
    assert [c.product.gtin for c in from_rows("displays", shared, TODAY)] == [None, None]
    assert from_rows("displays", [display(upc="036000291453")], TODAY)[0].product.gtin is None


def test_unsuitable_rows_are_skipped() -> None:
    skipped = [
        display(brand_name="Unknown Brand"),
        display(display_type="Signage Display"),
        display(markets="Japan"),
        display(date_available_on_market="2015-01-01T00:00:00.000"),
        display(model_name="S24A40*### (*=0-9)"),
        display(model_name="Monitor"),
        display(brand_name="Lenovo", model_name="D27490", model_number="x"),
    ]
    assert from_rows("displays", skipped, TODAY) == []


def test_computers_never_state_what_buyers_configure() -> None:
    row = {
        "pd_id": "9",
        "brand_name": "Lenovo",
        "model_name": "ThinkPad X99 Gen 7",
        "model_number": "21ZZ",
        "type": "Notebook",
        "operating_system_name": "Linux, Windows 11 Pro",
        "processor_brand": "Intel",
        "processor_name": "Core Ultra 9",
        "system_memory_ram_gb": "64",
        "integrated_display_diagonal_screen_size_in": "14.00",
        "date_available_on_market": "2025-05-01",
        "markets": "United States",
    }
    amd = {**row, "pd_id": "10", "processor_brand": "AMD"}
    (one,) = from_rows("computers", [row], TODAY)
    assert set(one.product.specs) == {"screen_size_in", "os", "cpu"}
    assert one.product.specs["cpu"].value == "Intel"
    (both,) = from_rows("computers", [row, amd], TODAY)
    assert set(both.product.specs) == {"screen_size_in", "os"}


def test_sizes_of_a_television_series_are_one_product() -> None:
    def tv(size: str, upc: str = "") -> dict[str, str]:
        return {
            "pd_id": size,
            "brand_name": "LG",
            "model_number": f"OLED{size}Z9PU*",
            "display_type": "OLED",
            "diagonal_viewable_screen_size_inches": f"{int(size) - 0.5}",
            "native_horizontal_resolution_pixels": "3840",
            "native_vertical_resolution_pixels": "2160",
            "date_available_on_market": "2025-05-01",
            "markets": "United States",
            "upc": upc,
        }

    (found,) = from_rows("televisions", [tv("48"), tv("65"), tv("77")], TODAY)
    assert (found.product.model, found.product.category) == ("OLED65Z9PU", "oled-tvs")
    (known,) = from_rows("televisions", [tv("65"), tv("48", "036000291452")], TODAY)
    assert known.product.model == "OLED48Z9PU"  # the one that can be identified


def entity(label: str, **claims: list[dict[str, Any]]) -> Item:
    raw = {"id": "Q42", "labels": {"en": {"value": label}}, "claims": claims}
    item = parse_item(raw)
    assert item is not None
    return item


def quantity(amount: str, unit: str = "1", rank: str = "normal") -> dict[str, Any]:
    value = {"amount": amount, "unit": unit if unit == "1" else f"http://www.wikidata.org/{unit}"}
    return {"rank": rank, "mainsnak": {"datavalue": {"type": "quantity", "value": value}}}


def reference(item: str) -> dict[str, Any]:
    value = {"id": item}
    return {
        "rank": "normal",
        "mainsnak": {"datavalue": {"type": "wikibase-entityid", "value": value}},
    }


def day(text: str, precision: int = 11) -> dict[str, Any]:
    value = {"time": f"+{text}T00:00:00Z", "precision": precision}
    return {"rank": "normal", "mainsnak": {"datavalue": {"type": "time", "value": value}}}


def test_a_processor_item_becomes_a_product_with_a_link_per_statement() -> None:
    item = entity(
        "Ryzen 7 9999X",
        P1141=[quantity("+8")],
        P7443=[quantity("+16")],
        P1041=[reference("Q7")],
        P2229=[quantity("+120", "Q25236")],
        P2149=[quantity("+4.2", "Q3276763")],
        P577=[day("2025-03-01")],
    )
    assert label_ids("processors", [item]) == {"Q7"}
    (found,) = from_items("processors", [item], {"Q7": "Socket AM9"}, TODAY)
    product = found.product
    assert (product.brand, product.name) == ("AMD", "AMD Ryzen 7 9999X Processor")
    assert {k: str(f.value) for k, f in product.specs.items()} == {
        "cores": "8",
        "threads": "16",
        "socket": "Socket AM9",
        "tdp_w": "120",
        "release_year": "2025",
    }  # the clock is left out: base or boost is not stated
    assert product.specs["cores"].source_url == "https://www.wikidata.org/wiki/Q42#P1141"
    assert product.description.startswith("An AMD processor with 8 cores, 16 threads")


def test_ambiguous_or_deprecated_statements_are_not_used() -> None:
    item = entity(
        "Ryzen 7 9999X",
        P1141=[quantity("+8"), quantity("+12")],
        P7443=[quantity("+16", rank="deprecated")],
        P2229=[quantity("+120", "Q1")],
        P1041=[reference("Q7")],
        P577=[day("2025-00-00", 9)],
    )
    (found,) = from_items("processors", [item], {"Q7": "Socket AM9"}, TODAY)
    assert set(found.product.specs) == {"socket", "release_year"}
    preferred = entity(
        "Ryzen 7 9999X",
        P1141=[quantity("+8"), quantity("+12", rank="preferred")],
        P7443=[quantity("+24")],
    )
    (found,) = from_items("processors", [preferred], {}, TODAY)
    assert str(found.product.specs["cores"].value) == "12"


def test_only_public_product_names_are_accepted() -> None:
    assert public_name("processors", "Intel Core i7-14700K") == ("Intel", "Core i7-14700K")
    assert public_name("processors", "PlayStation 4 Pro APU") is None
    assert public_name("graphics-cards", "GTX\u202f1060") == ("NVIDIA", "GeForce GTX 1060")
    assert public_name("graphics-cards", "GTX 1060 Mobile") is None
    assert public_name("smartphones", "Nokia 8.1") == ("Nokia", "8.1")
    assert public_name("smartphones", "SM-G991B") is None


def test_an_undated_or_old_phone_is_skipped() -> None:
    facts = {"P2067": [quantity("+170", "Q41803")], "P4140": [quantity("+3000", "Q3858002")]}
    assert from_items("smartphones", [entity("Galaxy S99", **facts)], {}, TODAY) == []
    old = entity("Galaxy S99", **facts, P577=[day("2012-05-01")])
    assert from_items("smartphones", [old], {}, TODAY) == []


def test_brands_are_balanced_and_identified_products_come_first() -> None:
    rows = [
        display(pd_id=str(n), model_name=f"T{n}99X", upc="036000291452" if n == 5 else "")
        for n in range(1, 6)
    ] + [display(pd_id="9", brand_name="BenQ", model_name="Q900", upc="")]
    picked = balanced(from_rows("displays", rows, TODAY), per_brand=2, total=3)
    assert [c.product.brand for c in picked] == ["BenQ", "Dell", "Dell"]
    assert picked[1].product.model == "T599X"


def test_small_helpers() -> None:
    assert external_id("HP", "Series 7 Pro+") == "rw-hp-series-7-pro-plus"
    assert [article(w) for w in ("27-inch", "85-inch", "IPS", "HP", "Dell")] == [
        "a",
        "an",
        "an",
        "an",
        "a",
    ]


def test_processor_platforms_of_a_line_are_one_product() -> None:
    def laptop(number: str, brand: str, model: str, day: str) -> dict[str, str]:
        return {
            "pd_id": number,
            "brand_name": brand,
            "model_name": model,
            "type": "Notebook",
            "operating_system_name": "Windows 11",
            "integrated_display_diagonal_screen_size_in": "14",
            "date_available_on_market": day,
            "markets": "United States",
        }

    rows = [
        laptop("1", "Lenovo", "IdeaPad Slim 5 14ZPH11", "2025-01-01"),
        laptop("2", "Lenovo", "IdeaPad Slim 5 14ZHP10", "2026-01-01"),
        laptop("3", "Lenovo", "IdeaPad Slim 5 16ZPH11", "2025-01-01"),
        laptop("4", "DELL", "Dell Pro Essential 14 PV99261", "2025-01-01"),
        laptop("5", "DELL", "Dell Pro Essential 14 PV99265", "2025-01-02"),
        laptop("6", "HP", "HP EliteBook 9 G9z 14 inch Notebook AI PC", "2025-01-01"),
        laptop("7", "HP", "HP EliteDesk 9 G1z Next-Gen AI Thin Client", "2025-01-01"),
    ]
    names = sorted(c.product.name for c in from_rows("computers", rows, TODAY))
    assert names == [
        "Dell Pro Essential 14 PV99265 Laptop",
        "HP EliteBook 9 G9z 14 inch Laptop",
        "Lenovo IdeaPad Slim 5 14ZHP10 Laptop",
        "Lenovo IdeaPad Slim 5 16ZPH11 Laptop",
    ]


def test_an_implausible_or_ambiguous_phone_figure_is_not_used() -> None:
    phone = entity(
        "Galaxy S99",
        P306=[reference("Q5")],
        P4140=[quantity("+6", "Q3858002")],
        P2067=[quantity("+170", "Q41803")],
        P577=[day("2025-05-01")],
    )
    (found,) = from_items("smartphones", [phone], {"Q5": "Android 15"}, TODAY)
    assert {k: str(f.value) for k, f in found.product.specs.items()} == {
        "os": "Android",  # the version may be the one at launch or an update
        "weight_g": "170",
        "release_year": "2025",
    }


def test_laptop_processors_are_not_retail_products() -> None:
    assert public_name("processors", "Intel Core i5-8250U") is None
    assert public_name("processors", "Intel Core i5-6440HQ") is None
    assert public_name("processors", "Intel Core i5-12400F") == ("Intel", "Core i5-12400F")
