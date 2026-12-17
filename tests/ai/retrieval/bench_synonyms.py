"""SHOP-077 benchmark: production synonym and category-alias search against K0, K1 and K2.

Run from `backend/` with the POSTGRES_* variables of a throwaway database that holds the seeded
demo catalog (`python bench.py synonyms --out FILE`). Not part of CI. The glossary may be tuned
on the `tuning` split only; the `heldout` split (including 31 queries written before the
glossary existed) is the honest estimate.
"""

from __future__ import annotations

import asyncio
import json
import math
import platform
import statistics
import subprocess
from pathlib import Path
from typing import Any

import judge
from corpus import connect, load_docs
from methods import Retriever
from prod import ProdRetriever

from app.core.settings import Settings
from app.database.engine import Database
from app.modules.catalog.search_glossary import GLOSSARY_VERSION

HERE = Path(__file__).resolve().parent
REPEATS = 3
STOREFRONT = [  # short storefront queries: with and without glossary words
    *("laptop", "gaming laptop", "wireless earbuds", "oled tv", "router", "ssd 1 tb", "mouse"),
    *("notebook", "cellphone", "earphones", "gamepad", "television", "hard drive", "wifi"),
    *("ram 32gb", "power bank", "graphics card", "gpu", "cpu", "soundbar", "pc", "keyboard"),
    *("headset", "smartphone 5g", "monitor 144 hz", "charger 65w", "tablet", "vexel", "usb c"),
]
METRICS = {
    "recall@10": judge.recall_at_k,
    "precision@10": judge.precision_at_k,
    "ndcg@10": judge.ndcg_at_k,
    "mrr": judge.mrr,
}


def evaluate(
    ids: list[str], ranked: dict[str, list[int]], grades: dict[str, Any]
) -> dict[str, Any]:
    out = {
        name: statistics.fmean([fn(ranked[q], grades[q]) for q in ids if grades[q]] or [math.nan])
        for name, fn in METRICS.items()
    }
    out["queries"] = float(len(ids))
    return out


def hardware() -> str:
    chip = subprocess.run(
        ["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True, text=True, check=False
    ).stdout.strip()
    return f"{chip or platform.processor()} ({platform.machine()}), {platform.platform()}"


async def run(commit: str) -> dict[str, Any]:
    data = json.loads((HERE / "queries_v2.json").read_text())
    queries = data["queries"]
    with connect() as conn:
        docs = load_docs(conn)
        cats = conn.execute(
            "SELECT c.slug, c.name, p.slug FROM categories c LEFT JOIN categories p ON p.id = c.parent_id"
        ).fetchall()
    base = Retriever(None, docs, [tuple(c) for c in cats])  # type: ignore[arg-type,misc]
    from bench import engine

    base.engine = engine()
    database = Database(Settings())
    prod = ProdRetriever(base, database)
    by_id = {d.id: d for d in docs}
    grades = {
        q["id"]: {d.id: judge.grade(d, q) for d in docs if judge.grade(d, q) > 0} for q in queries
    }
    assert all(any(g == 2 for g in grades[q["id"]].values()) for q in queries)

    def sync(fn: Any) -> Any:
        async def call(q: dict[str, Any]) -> tuple[list[int], float]:
            import time

            start = time.perf_counter()
            ids = fn(q)
            return ids, (time.perf_counter() - start) * 1000

        return call

    methods: dict[str, Any] = {
        "K0 customer search today (sync SQL)": sync(base.keyword_raw),
        "K1 assistant today": sync(base.assistant),
        "K2 synonyms OR-ranked (benchmark glossary)": sync(base.keyword_synonyms),
        "P0 customer search, expansion off": lambda q: prod.customer(q, False),
        "P1 customer search, expansion on": lambda q: prod.customer(q, True),
        "P2 assistant, glossary aliases and expansion": lambda q: prod.assistant(q, True),
    }
    ranked: dict[str, dict[str, list[int]]] = {m: {} for m in methods}
    lat: dict[str, list[float]] = {m: [] for m in methods}
    for name, fn in methods.items():
        for q in queries:
            await fn(q)  # warm-up
            runs = [await fn(q) for _ in range(REPEATS)]
            ranked[name][q["id"]] = runs[0][0][: judge.K]
            lat[name] += [ms for _, ms in runs]
    splits = {
        "tuning": [q["id"] for q in queries if q["split"] == "tuning"],
        "heldout": [q["id"] for q in queries if q["split"] == "heldout"],
        "heldout_new": [
            q["id"] for q in queries if q["split"] == "heldout" and q["origin"] == "new"
        ],
        "heldout_v1": [q["id"] for q in queries if q["split"] == "heldout" and q["origin"] == "v1"],
        "all": [q["id"] for q in queries],
    }
    leaks = sum(
        not judge.passes_filters(by_id[i], q)
        for m in methods
        for q in queries
        for i in ranked[m][q["id"]]
    )
    kinds = sorted({q["kind"] for q in queries})
    heldout = set(splits["heldout"])
    report: dict[str, Any] = {
        "queries_version": data["version"],
        "glossary_version": GLOSSARY_VERSION,
        "commit": commit,
        "hardware": hardware(),
        "catalog": data["catalog"],
        "filter_violations": leaks,
        "metrics": {
            split: {m: evaluate(ids, ranked[m], grades) for m in methods}
            for split, ids in splits.items()
        },
        "heldout_by_kind": {
            kind: {
                m: evaluate(
                    [q["id"] for q in queries if q["kind"] == kind and q["id"] in heldout],
                    ranked[m],
                    grades,
                )
                for m in methods
            }
            for kind in kinds
        },
        "latency_ms": {
            m: {"p50": judge.percentile(v, 0.5), "p95": judge.percentile(v, 0.95), "max": max(v)}
            for m, v in lat.items()
        },
        "top10": {
            m: {q: [by_id[i].slug for i in ids] for q, ids in ranked[m].items()} for m in methods
        },
    }
    from bench import paired_ci

    held = {q: g for q, g in grades.items() if q in heldout}
    report["paired_heldout"] = {
        f"{a} minus {b}": {
            name: paired_ci(
                {q: ranked[a][q] for q in held}, {q: ranked[b][q] for q in held}, held, fn
            )
            for name, fn in (("recall@10", judge.recall_at_k), ("ndcg@10", judge.ndcg_at_k))
        }
        for a, b in (
            ("P2 assistant, glossary aliases and expansion", "K1 assistant today"),
            (
                "P2 assistant, glossary aliases and expansion",
                "K2 synonyms OR-ranked (benchmark glossary)",
            ),
            ("P1 customer search, expansion on", "P0 customer search, expansion off"),
        )
    }
    sf = json.loads((HERE / "queries_storefront.json").read_text())["queries"]
    sf_grades = {
        q["id"]: {d.id: judge.grade(d, q) for d in docs if judge.grade(d, q) > 0} for q in sf
    }
    sf_ranked: dict[str, dict[str, list[int]]] = {"off": {}, "on": {}}
    for expand in (False, True):
        for q in sf:
            sf_ranked["on" if expand else "off"][q["id"]] = (await prod.customer(q, expand))[0]
    report["storefront_quality"] = {
        group: {
            mode: evaluate([q["id"] for q in sf if q["control"] == is_control], r, sf_grades)
            for mode, r in sf_ranked.items()
        }
        for group, is_control in (("glossary words", False), ("controls", True))
    }
    report["storefront_controls_unchanged"] = all(
        sf_ranked["off"][q["id"]] == sf_ranked["on"][q["id"]] for q in sf if q["control"]
    )
    storefront: dict[str, dict[str, float]] = {}
    for expand in (False, True):
        samples: list[float] = []
        for text in STOREFRONT:
            await prod.listing({"q": text, "page_size": 24}, expand)
            samples += [
                (await prod.listing({"q": text, "page_size": 24}, expand))[1]
                for _ in range(REPEATS)
            ]
        storefront["on" if expand else "off"] = {
            "p50": judge.percentile(samples, 0.5),
            "p95": judge.percentile(samples, 0.95),
            "max": max(samples),
        }
    report["storefront_latency_ms"] = storefront
    report["storefront_queries"] = len(STOREFRONT)
    await database.dispose()
    return report


def main(out: Path) -> None:
    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=False
    ).stdout.strip()
    report = asyncio.run(run(commit))
    out.write_text(json.dumps(report, indent=1))
    print(f"report written to {out}; filter violations: {report['filter_violations']}")
