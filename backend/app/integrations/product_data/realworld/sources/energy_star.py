"""ENERGY STAR certified products (US EPA open data, public domain by default).

SODA datasets on data.energystar.gov, read page by page in a stable order. Rows are flat text;
only the selected columns are requested and kept. The ENERGY STAR mark is never shown.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from pydantic import TypeAdapter, ValidationError

from app.integrations.product_data.realworld.sources.base import JsonSource

HOST = "https://data.energystar.gov"
PAGE_SIZE = 1000
MAX_PAGES = 10
PRODUCT_ID = re.compile(r"[0-9]{1,12}")
Row = dict[str, str]
_Rows = TypeAdapter(list[Row])

DATASETS: dict[str, tuple[str, tuple[str, ...]]] = {
    "displays": (
        "qbg3-d468",
        (
            "pd_id",
            "brand_name",
            "model_name",
            "model_number",
            "upc",
            "display_type",
            "panel_type",
            "native_resolution_pixels",
            "screen_size_inches",
            "maximum_luminance_candelas",
            "usb_c_with_power_delivery",
            "date_available_on_market",
            "markets",
        ),
    ),
    "televisions": (
        "pd96-rr3d",
        (
            "pd_id",
            "brand_name",
            "model_name",
            "model_number",
            "upc",
            "display_type",
            "backlight_technology_type",
            "diagonal_viewable_screen_size_inches",
            "native_horizontal_resolution_pixels",
            "native_vertical_resolution_pixels",
            "date_available_on_market",
            "markets",
        ),
    ),
    "computers": (
        "rxdj-2c88",
        (
            "pd_id",
            "brand_name",
            "model_name",
            "model_number",
            "upc",
            "type",
            "operating_system_name",
            "processor_brand",
            "integrated_display_diagonal_screen_size_in",
            "date_available_on_market",
            "markets",
        ),
    ),
}


def row_url(dataset: str, row: Row) -> str:
    """The public record of one certified product."""
    return f"{HOST}/resource/{DATASETS[dataset][0]}.json?pd_id={row['pd_id']}"


class EnergyStar(JsonSource):
    name = "energy_star"

    async def rows(self, dataset: str) -> Sequence[Row]:
        identifier, columns = DATASETS[dataset]
        found: list[Row] = []
        for page in range(MAX_PAGES):
            payload = await self._json(
                "list_products",
                f"{HOST}/resource/{identifier}.json",
                {
                    "$select": ",".join(columns),
                    "$order": "pd_id",
                    "$limit": str(PAGE_SIZE),
                    "$offset": str(page * PAGE_SIZE),
                },
            )
            try:
                rows = _Rows.validate_python(payload)
            except ValidationError:
                raise self._invalid("unexpected row shape", "list_products") from None
            found += [row for row in rows if PRODUCT_ID.fullmatch(row.get("pd_id", ""))]
            if len(rows) < PAGE_SIZE:
                return found
        raise self._invalid("too many pages", "list_products")
