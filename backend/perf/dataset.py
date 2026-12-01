"""The complete dataset: generation, canonical serialization, hashes and files."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from perf import DATASET_VERSION, DEFAULT_SEED
from perf.commerce import generate_customers, generate_orders
from perf.products import Record, generate_products
from perf.taxonomy import LEAVES

# AC-028 and PRD 14.1 define the defaults; tests use smaller sizes.
DEFAULT_PRODUCTS = 10_000
DEFAULT_CUSTOMERS = 500
DEFAULT_ORDERS = 5_000


@dataclass(frozen=True, slots=True)
class DatasetSize:
    products: int = DEFAULT_PRODUCTS
    customers: int = DEFAULT_CUSTOMERS
    orders: int = DEFAULT_ORDERS

    def __post_init__(self) -> None:
        if self.products < len(LEAVES):
            raise ValueError(f"products must be at least {len(LEAVES)} (one per leaf category)")
        if self.customers < 1 or self.orders < 0:
            raise ValueError("customers must be at least 1 and orders must not be negative")


@dataclass(frozen=True, slots=True)
class Dataset:
    seed: int
    brands: list[str]
    products: list[Record]
    customers: list[Record]
    orders: list[Record]


def generate(seed: int = DEFAULT_SEED, size: DatasetSize | None = None) -> Dataset:
    size = size or DatasetSize()
    brands, products = generate_products(seed, size.products)
    customers = generate_customers(seed, size.customers)
    orders = generate_orders(seed, size.orders, customers, products)
    return Dataset(seed, brands, products, customers, orders)


def to_jsonl(records: list[Record]) -> bytes:
    """Canonical JSON Lines: sorted keys, compact separators, ASCII, LF endings."""
    lines = (json.dumps(r, sort_keys=True, separators=(",", ":")) for r in records)
    return "".join(f"{line}\n" for line in lines).encode("ascii")


def render(dataset: Dataset) -> dict[str, bytes]:
    """File name to exact bytes, including the manifest (no timestamps: byte-identical)."""
    files = {
        "products.jsonl": to_jsonl(dataset.products),
        "customers.jsonl": to_jsonl(dataset.customers),
        "orders.jsonl": to_jsonl(dataset.orders),
    }
    manifest = {
        "dataset_version": DATASET_VERSION,
        "seed": dataset.seed,
        "counts": {
            "products": len(dataset.products),
            "customers": len(dataset.customers),
            "orders": len(dataset.orders),
            "reviews": sum(len(p["reviews"]) for p in dataset.products),
        },
        "sha256": {name: hashlib.sha256(data).hexdigest() for name, data in files.items()},
    }
    files["manifest.json"] = (json.dumps(manifest, sort_keys=True, indent=2) + "\n").encode("ascii")
    return files


def write(dataset: Dataset, directory: Path) -> dict[str, bytes]:
    """Write the rendered files into `directory` (created if missing)."""
    files = render(dataset)
    directory.mkdir(parents=True, exist_ok=True)
    for name, data in files.items():
        (directory / name).write_bytes(data)
    return files
