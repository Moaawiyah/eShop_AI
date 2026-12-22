"""Fictional records shaped like verified products: no real brand or value is in the tests."""

from __future__ import annotations

from typing import Any

PAGE = "https://maker.example.com/specs"


def fact(value: Any, quote: str, **over: Any) -> dict[str, Any]:
    return {"value": value, "source_url": PAGE, "quote": quote, **over}


def photograph(**over: Any) -> dict[str, Any]:
    return {
        "url": "https://upload.example.org/thumb/photo.jpg",
        "page_url": "https://commons.example.org/wiki/File:Photo.jpg",
        "license": "cc-by-4.0",
        "author": "Pat Example",
        "reviewed_on": "2026-12-22",
        "review": "The model name is printed on the front.",
        **over,
    }


def record(model: str = "Strider 7", **over: Any) -> dict[str, Any]:
    slug = model.lower().replace(" ", "-")
    return {
        "external_id": f"rw-vexel-{slug}",
        "brand": "Vexel",
        "model": model,
        "name": f"Vexel {model} Headphones",
        "category": "over-ear-headphones",
        "description": "Wireless headphones with up to 30 hours of battery life.",
        "source": {"name": "Vexel specifications", "url": PAGE, "verified_on": "2026-12-22"},
        "specs": {
            "battery_hours": fact(30, "Battery life: up to 30 hours"),
            "wireless": fact(True, "Bluetooth 5.3", note="Bluetooth headphones"),
        },
        **over,
    }


def document(*records: dict[str, Any]) -> dict[str, Any]:
    return {"schema": "realworld-catalog/1", "records": list(records)}
