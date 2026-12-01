"""Self-contained category tree for the performance dataset (all slugs `perf-` prefixed).

Eight top-level categories with two to four leaves each. Top-level categories
carry one attribute, leaves two or three; attributes are inherited (FR-CAT-003).
The tree is data, so the file is longer than the usual 150-line target.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from app.modules.catalog.domain import AttributeType


@dataclass(frozen=True, slots=True)
class AttributeDef:
    key: str
    name: str
    data_type: AttributeType
    unit: str | None
    choices: tuple[Any, ...]

    def convert(self, choice: Any) -> Decimal | str | bool:
        """A choice as the typed specification value."""
        if self.data_type is AttributeType.NUMERIC:
            return Decimal(str(choice))
        return bool(choice) if self.data_type is AttributeType.BOOLEAN else str(choice)


@dataclass(frozen=True, slots=True)
class LeafDef:
    slug: str
    name: str
    noun: str
    price_dollars: tuple[int, int]
    attributes: tuple[AttributeDef, ...]


@dataclass(frozen=True, slots=True)
class TopDef:
    slug: str
    name: str
    attributes: tuple[AttributeDef, ...]
    leaves: tuple[LeafDef, ...]


def num(key: str, name: str, unit: str | None, *choices: Any) -> AttributeDef:
    return AttributeDef(key, name, AttributeType.NUMERIC, unit, choices)


def txt(key: str, name: str, *choices: str) -> AttributeDef:
    return AttributeDef(key, name, AttributeType.TEXT, None, choices)


def flag(key: str, name: str) -> AttributeDef:
    return AttributeDef(key, name, AttributeType.BOOLEAN, None, (True, False))


def leaf(slug: str, name: str, noun: str, low: int, high: int, *attrs: AttributeDef) -> LeafDef:
    return LeafDef(f"perf-{slug}", name, noun, (low, high), attrs)


def top(slug: str, name: str, *leaves: LeafDef) -> TopDef:
    warranty = num("warranty_months", "Warranty", "months", 12, 24, 36)
    return TopDef(f"perf-{slug}", name, (warranty,), leaves)


_wireless = flag("wireless", "Wireless")
_res = txt("resolution", "Resolution", "1080p", "1440p", "4K", "8K")
_mem = num("ram_gb", "Memory", "GB", 8, 16, 32, 64)
_battery_h = num("battery_hours", "Battery life", "h", 8, 20, 30, 50)

TAXONOMY: tuple[TopDef, ...] = (
    top(
        "computers",
        "Computers",
        leaf(
            "laptops",
            "Laptops",
            "Laptop",
            400,
            2500,
            _mem,
            num("screen_size_in", "Screen size", "in", "13.3", 14, "15.6", "17.3"),
            txt("storage_type", "Storage type", "SSD", "HDD", "Hybrid"),
        ),
        leaf(
            "desktops",
            "Desktops",
            "Desktop",
            500,
            3000,
            _mem,
            txt("form_factor", "Form factor", "Tower", "Mini", "All-in-one"),
            flag("gaming_ready", "Gaming ready"),
        ),
        leaf(
            "tablets",
            "Tablets",
            "Tablet",
            150,
            1400,
            num("screen_size_in", "Screen size", "in", 8, "10.9", 11, "12.9"),
            num("storage_gb", "Storage", "GB", 64, 128, 256, 512),
            flag("cellular", "Cellular"),
        ),
    ),
    top(
        "phones",
        "Phones",
        leaf(
            "smartphones",
            "Smartphones",
            "Smartphone",
            200,
            1600,
            num("storage_gb", "Storage", "GB", 64, 128, 256, 512, 1024),
            num("screen_size_in", "Screen size", "in", "5.8", "6.1", "6.7"),
            flag("five_g", "5G"),
        ),
        leaf(
            "feature-phones",
            "Feature phones",
            "Feature phone",
            30,
            150,
            num("battery_mah", "Battery", "mAh", 1000, 1500, 2000),
            flag("dual_sim", "Dual SIM"),
            txt("color", "Color", "Black", "Silver", "Blue"),
        ),
        leaf(
            "phone-chargers",
            "Chargers",
            "Charger",
            10,
            90,
            num("power_w", "Power", "W", 20, 30, 45, 65, 100),
            num("ports", "Ports", None, 1, 2, 3),
            flag("gan", "GaN technology"),
        ),
    ),
    top(
        "audio",
        "Audio",
        leaf(
            "headphones",
            "Headphones",
            "Headphones",
            20,
            450,
            _wireless,
            txt("type", "Type", "Over-ear", "On-ear", "In-ear"),
            _battery_h,
        ),
        leaf(
            "speakers",
            "Speakers",
            "Speaker",
            25,
            600,
            _wireless,
            num("power_w", "Power", "W", 10, 20, 40, 100),
            txt("water_rating", "Water rating", "None", "IPX4", "IPX7"),
        ),
        leaf(
            "soundbars",
            "Soundbars",
            "Soundbar",
            80,
            1200,
            txt("channels", "Channels", "2.0", "2.1", "5.1", "7.1.2"),
            flag("subwoofer", "Subwoofer"),
            _wireless,
        ),
    ),
    top(
        "tv-video",
        "TV and Video",
        leaf(
            "televisions",
            "Televisions",
            "Television",
            200,
            3500,
            _res,
            num("screen_size_in", "Screen size", "in", 32, 43, 55, 65, 77),
            txt("panel", "Panel", "LED", "OLED", "QLED"),
        ),
        leaf(
            "projectors",
            "Projectors",
            "Projector",
            150,
            2500,
            _res,
            num("brightness_lumens", "Brightness", "lm", 500, 1500, 3000),
            flag("short_throw", "Short throw"),
        ),
    ),
    top(
        "gaming",
        "Gaming",
        leaf(
            "consoles",
            "Consoles",
            "Console",
            250,
            700,
            num("storage_gb", "Storage", "GB", 512, 825, 1024, 2048),
            txt("edition", "Edition", "Standard", "Digital", "Pro"),
            _res,
        ),
        leaf(
            "controllers",
            "Controllers",
            "Controller",
            20,
            220,
            _wireless,
            num("battery_hours", "Battery life", "h", 10, 20, 40),
            txt("layout", "Layout", "Standard", "Compact", "Pro"),
        ),
        leaf(
            "gaming-keyboards",
            "Gaming keyboards",
            "Keyboard",
            25,
            300,
            _wireless,
            txt("switch_type", "Switch type", "Linear", "Tactile", "Clicky"),
            flag("rgb", "RGB lighting"),
        ),
    ),
    top(
        "cameras",
        "Cameras",
        leaf(
            "mirrorless",
            "Mirrorless cameras",
            "Camera",
            600,
            4000,
            num("megapixels", "Resolution", "MP", 20, 24, 33, 45, 61),
            flag("weather_sealed", "Weather sealed"),
            txt("sensor", "Sensor", "APS-C", "Full frame"),
        ),
        leaf(
            "action-cameras",
            "Action cameras",
            "Action camera",
            100,
            550,
            txt("max_video", "Max video", "1080p", "4K", "5.3K"),
            num("waterproof_m", "Waterproof", "m", 5, 10, 18),
            flag("stabilization", "Stabilization"),
        ),
        leaf(
            "lenses",
            "Lenses",
            "Lens",
            150,
            2500,
            num("focal_length_mm", "Focal length", "mm", 24, 35, 50, 85, 135),
            txt("aperture", "Max aperture", "f/1.4", "f/1.8", "f/2.8", "f/4"),
            flag("image_stabilization", "Image stabilization"),
        ),
        leaf(
            "tripods",
            "Tripods",
            "Tripod",
            20,
            350,
            num("max_height_cm", "Max height", "cm", 100, 150, 180),
            num("load_kg", "Max load", "kg", 3, 6, 12),
            txt("material", "Material", "Aluminum", "Carbon fiber"),
        ),
    ),
    top(
        "wearables",
        "Wearables",
        leaf(
            "smartwatches",
            "Smartwatches",
            "Smartwatch",
            100,
            800,
            num("battery_days", "Battery life", "days", 1, 2, 5, 10),
            flag("gps", "GPS"),
            flag("cellular", "Cellular"),
        ),
        leaf(
            "fitness-trackers",
            "Fitness trackers",
            "Fitness tracker",
            30,
            250,
            num("battery_days", "Battery life", "days", 5, 7, 14),
            flag("heart_rate", "Heart-rate sensor"),
            txt("strap", "Strap", "Silicone", "Nylon", "Metal"),
        ),
    ),
    top(
        "smart-home",
        "Smart Home",
        leaf(
            "security-cameras",
            "Security cameras",
            "Security camera",
            30,
            400,
            _res,
            flag("night_vision", "Night vision"),
            flag("outdoor", "Outdoor"),
        ),
        leaf(
            "smart-lighting",
            "Smart lighting",
            "Smart bulb",
            8,
            120,
            num("brightness_lumens", "Brightness", "lm", 450, 800, 1100),
            txt("color_mode", "Color mode", "White", "Tunable white", "RGB"),
            flag("hub_required", "Hub required"),
        ),
        leaf(
            "thermostats",
            "Thermostats",
            "Thermostat",
            60,
            350,
            flag("learning", "Learning mode"),
            _wireless,
            txt("compatibility", "Compatibility", "Gas", "Electric", "Heat pump"),
        ),
    ),
)

LEAVES: tuple[tuple[TopDef, LeafDef], ...] = tuple((t, lf) for t in TAXONOMY for lf in t.leaves)
# Every category definition (tops first) that owns attributes.
OWNERS: tuple[TopDef | LeafDef, ...] = (*TAXONOMY, *(leaf_def for _, leaf_def in LEAVES))
