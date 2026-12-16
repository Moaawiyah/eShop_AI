"""Static specification glossary, consulted before the model (FR-AI-006).

Entries are fixed plain text: no prices, no product names, nothing from the catalog.
Matching is whole-word on the user's text; the first (longest) term wins.
"""

from __future__ import annotations

import re

GLOSSARY: dict[str, str] = {
    "ram": "RAM is the short-term memory a device uses while it works. More RAM (for example 16 GB "
    "instead of 8 GB) helps with many apps, large files and video editing.",
    "ssd": "An SSD is flash storage with no moving parts. It is much faster than a hard disk, so "
    "the system starts and loads files quickly.",
    "hdd": "An HDD is a spinning-disk drive. It stores a lot for less money but is slower and "
    "less shock resistant than an SSD.",
    "gpu": "The GPU (graphics card) draws images and video. A stronger GPU matters for gaming, "
    "3D work and video editing.",
    "cpu": "The CPU (processor) runs the programs. More cores and a higher clock speed make "
    "demanding tasks faster.",
    "refresh rate": "Refresh rate (in Hz) is how many times per second a screen redraws. 120 Hz "
    "or more looks smoother in games and when scrolling.",
    "resolution": "Resolution is the number of pixels on a screen, such as 1920x1080 (Full HD) "
    "or 3840x2160 (4K). More pixels give a sharper picture.",
    "oled": "OLED screens light each pixel individually, which gives true blacks, strong contrast "
    "and wide viewing angles.",
    "ips": "IPS panels keep colors accurate and consistent from wide viewing angles.",
    "hdr": "HDR lets a screen show brighter highlights and deeper shadows for a more lifelike "
    "picture.",
    "anc": "Active noise cancelling (ANC) uses microphones to cancel steady background noise such "
    "as engines or fans.",
    "noise cancelling": "Active noise cancelling uses microphones to cancel steady background "
    "noise such as engines or fans.",
    "bluetooth": "Bluetooth is a short-range wireless connection used by headphones, speakers and "
    "keyboards.",
    "usb-c": "USB-C is a small reversible connector. Depending on the device it can carry power, "
    "data and video.",
    "wifi 6": "Wi-Fi 6 is a newer wireless standard with better speed and capacity when many "
    "devices share one network.",
    "wi-fi 6": "Wi-Fi 6 is a newer wireless standard with better speed and capacity when many "
    "devices share one network.",
    "mah": "mAh (milliamp-hours) measures battery capacity. A higher number usually means longer "
    "use between charges, depending on the device.",
    "ppi": "PPI (pixels per inch) is how densely pixels are packed. A higher PPI looks sharper.",
    "dpi": "DPI is how sensitive a mouse is. A higher DPI moves the cursor farther for the same "
    "hand movement.",
    "nvme": "NVMe is a fast connection for SSDs. NVMe drives are several times faster than older "
    "SATA drives.",
    "ddr5": "DDR5 is the newer memory generation: faster than DDR4 and more efficient.",
    "tdp": "TDP (thermal design power) is roughly how much heat a chip produces and so how much "
    "power and cooling it needs.",
    "5g": "5G is the newest mobile network generation, with faster downloads and lower delay than "
    "4G where it is available.",
    "response time": "Response time (in ms) is how quickly a monitor pixel changes color. Lower "
    "values reduce motion blur in fast games.",
    "adaptive sync": "Adaptive sync (such as FreeSync or G-Sync) matches the screen refresh rate "
    "to the game's frame rate to avoid tearing.",
    "megapixel": "Megapixels (MP) count the pixels a camera sensor captures. More is not always "
    "better: sensor size and lens quality matter as much.",
}
PATTERNS = [
    (term, re.compile(rf"(?<![\w-]){re.escape(term).replace(r'\ ', r'[ -]?')}(?![\w-])"))
    for term in sorted(GLOSSARY, key=len, reverse=True)
]
ALIASES = {"megapixels": "megapixel", "noise canceling": "noise cancelling", "ssds": "ssd"}


def lookup(text: str) -> tuple[str, str] | None:
    """The `(term, explanation)` for the first glossary term found in `text`, if any."""
    lowered = text.lower()
    for alias, term in ALIASES.items():
        lowered = lowered.replace(alias, term)
    for term, pattern in PATTERNS:
        if pattern.search(lowered):
            return term, GLOSSARY[term]
    return None
