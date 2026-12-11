"""Coarse device labels from the User-Agent (SHOP-048): browser and OS family only.

A tiny dependency-free parser. The raw header is never stored (it is a fingerprinting
vector); IP addresses are deliberately not stored or shown either.
"""

from __future__ import annotations

UNKNOWN = "Unknown device"
MAX_AGENT_LENGTH = 512
# Order matters: Edge and Opera also say "Chrome"; Chrome also says "Safari".
BROWSERS = (
    ("Edg/", "Edge"),
    ("EdgA/", "Edge"),
    ("OPR/", "Opera"),
    ("Firefox/", "Firefox"),
    ("FxiOS/", "Firefox"),
    ("CriOS/", "Chrome"),
    ("Chrome/", "Chrome"),
    ("Safari/", "Safari"),
)
# Mobile markers first: Android UAs also contain "Linux", iPhone UAs "like Mac OS X".
SYSTEMS = (
    ("Android", "Android"),
    ("iPhone", "iOS"),
    ("iPad", "iOS"),
    ("Windows", "Windows"),
    ("Mac OS X", "macOS"),
    ("CrOS", "ChromeOS"),
    ("Linux", "Linux"),
)


def device_label(user_agent: str | None) -> str:
    """`"Chrome on macOS"`, `"Firefox"`, `"Android"` or `"Unknown device"`."""
    if not user_agent:
        return UNKNOWN
    agent = user_agent[:MAX_AGENT_LENGTH]
    browser = next((name for marker, name in BROWSERS if marker in agent), None)
    system = next((name for marker, name in SYSTEMS if marker in agent), None)
    if browser and system:
        return f"{browser} on {system}"
    return browser or system or UNKNOWN
