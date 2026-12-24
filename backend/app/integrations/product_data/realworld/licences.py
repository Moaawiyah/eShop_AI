"""Licences a photograph may carry (ADR-0018, ADR-0029): CC0, public domain, CC BY, CC BY-SA."""

from __future__ import annotations

import re

LICENCES: dict[str, str] = {
    "cc0-1.0": "CC0 1.0",
    "public-domain": "Public domain",
    **{f"cc-by-{v}": f"CC BY {v}" for v in ("2.0", "2.5", "3.0", "4.0")},
    **{f"cc-by-sa-{v}": f"CC BY-SA {v}" for v in ("2.0", "2.5", "3.0", "4.0")},
}
_SHORT_NAME = re.compile(r"cc[ -]by(-sa)?[ -](\d\.\d)", re.IGNORECASE)


def licence_id(short_name: str) -> str | None:
    """The identifier of a Commons `LicenseShortName`, or None when it is not permitted
    (NC, ND, GFDL-only, country ports and unknown texts are all refused)."""
    text = short_name.strip()
    if text.casefold() in ("cc0", "cc0 1.0"):
        return "cc0-1.0"
    if text.casefold() == "public domain":
        return "public-domain"
    match = _SHORT_NAME.fullmatch(text)
    if match is None:
        return None
    found = f"cc-by{(match.group(1) or '').lower()}-{match.group(2)}"
    return found if found in LICENCES else None


def attribution(author: str, licence: str) -> str:
    """The credit line shown with a photograph."""
    return f"{author} / {LICENCES[licence]}, via Wikimedia Commons"
