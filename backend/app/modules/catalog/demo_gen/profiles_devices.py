"""Profiles of the computing, phone, display and gaming categories (SHOP-063)."""

from __future__ import annotations

from app.modules.catalog.demo_gen.profiles import (
    COMPUTER,
    DISPLAY,
    DISPLAY_BRANDS,
    GAME_BRANDS,
    GPU,
    LAPTOP,
    LAPTOP_BRANDS,
    PHONE,
    PHONE_BRANDS,
    WIRELESS_AUDIO,
    Profile,
)  # fmt: skip

TV = {
    **DISPLAY,
    "screen_size_in": (32, 43, 55, 65, 77),
    "refresh_rate_hz": (60, 60, 120, 120),
    "smart_platform": ("Open Linux TV", "Aurora TV", "Lumen TV"),
    "hdr_format": ("HDR10", "HDR10+"),
}
MONITOR = {
    **DISPLAY,
    "screen_size_in": (22, 24, 27, 32, 34),
    "refresh_rate_hz": (60, 75, 144, 240),
    "response_time_ms": (8, 5, 4, 2, 1),
    "adaptive_sync": (False, True),
}
CONSOLE = {
    "platform": ("Forge Core", "Trinova Orbit"),
    "storage_gb": (512, 825, 1000, 2000),
    "max_resolution": ("1920x1080", "2560x1440", "3840x2160"),
    "portable": (False, True),
}
GEAR = {"platform": ("Multi-platform", "Forge Core", "Trinova Orbit"), **WIRELESS_AUDIO}
PHONES = {**PHONE, "camera_mp": (48, 50, 108, 200), "battery_mah": (4200, 4600, 5000, 5400)}

DEVICE_PROFILES: tuple[Profile, ...] = (
    Profile("laptops-computers/laptops/gaming-laptops", "LC-GL", ("Gaming Laptop",), LAPTOP_BRANDS,
            (99999, 279999), {**LAPTOP, "gpu": GPU[1:], "refresh_rate_hz": (120, 144, 165, 240)},
            "screen_size_in"),
    Profile("laptops-computers/laptops/ultrabooks", "LC-UB", ("Ultrabook",), LAPTOP_BRANDS,
            (69999, 189999), LAPTOP, "screen_size_in"),
    Profile("laptops-computers/desktop-computers", "LC-DT", ("Desktop PC", "Mini PC"),
            LAPTOP_BRANDS, (49999, 229999),
            {**COMPUTER, "form_factor": ("Mini PC", "Tower"), "gpu": GPU}),
    Profile("smartphones-tablets/smartphones/flagship-phones", "ST-FP", ("Phone", "Pro Phone"),
            PHONE_BRANDS, (79999, 139999),
            {**PHONES, "has_5g": (True,)}, "storage_gb"),
    Profile("smartphones-tablets/smartphones/budget-phones", "ST-BP", ("Phone", "Lite Phone"),
            PHONE_BRANDS, (11999, 34999),
            {**PHONES, "has_5g": (False, True)}, "storage_gb"),
    Profile("smartphones-tablets/tablets", "ST-TB", ("Tablet",), PHONE_BRANDS, (12999, 89999),
            {**PHONE, "screen_size_in": (8, 10.1, 10.9, 11, 12.9), "has_cellular": (False, True),
             "stylus_support": (False, True)}, "screen_size_in"),
    Profile("tvs-monitors/tvs/oled-tvs", "TV-OL", ("OLED TV",), DISPLAY_BRANDS, (99999, 349999),
            {**TV, "panel_type": ("OLED",), "screen_size_in": (48, 55, 65, 77, 83)},
            "screen_size_in"),
    Profile("tvs-monitors/tvs/led-tvs", "TV-LT", ("LED TV", "Smart TV"), DISPLAY_BRANDS,
            (22999, 99999), {**TV, "panel_type": ("VA", "IPS")}, "screen_size_in"),
    Profile("tvs-monitors/monitors/gaming-monitors", "TV-GM", ("Gaming Monitor",),
            DISPLAY_BRANDS, (24999, 89999),
            {**MONITOR, "refresh_rate_hz": (120, 144, 165, 240, 360), "adaptive_sync": (True,)},
            "screen_size_in"),
    Profile("tvs-monitors/monitors/office-monitors", "TV-OM", ("Office Monitor", "Monitor"),
            DISPLAY_BRANDS, (10999, 49999), {**MONITOR, "panel_type": ("IPS", "VA")},
            "screen_size_in"),
    Profile("gaming-consoles-accessories/consoles", "GC-CO", ("Console", "Handheld Console"),
            GAME_BRANDS, (24999, 59999), CONSOLE, "storage_gb"),
    Profile("gaming-consoles-accessories/gaming-accessories/controllers", "GC-CT",
            ("Controller", "Gamepad"), GAME_BRANDS, (3999, 17999), GEAR),
    Profile("gaming-consoles-accessories/gaming-accessories/gaming-headsets", "GC-GH",
            ("Gaming Headset",), GAME_BRANDS, (3999, 24999),
            {**GEAR, "surround_sound": (False, True)}),
)  # fmt: skip
