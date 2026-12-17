"""SHOP-072 retrieval benchmark driver (not run in CI; needs a pgvector database and weights).

    export  write corpus.json and queries.json (budget phrase stripped) for embed.py
    load    load vectors from embed.py into `bench.<table>` (pgvector, scratch schema)
    run     compute Recall@10, nDCG@10, MRR and latency for every method; write a JSON report
    synonyms  SHOP-077: production synonym search against K0, K1 and K2 (tuning and held-out)
    scale   time exact and HNSW vector queries over 10,000 synthetic vectors

Run from `backend/` so the application packages are importable, with the POSTGRES_* variables
of a throwaway database (see README.md). Nothing here touches production code or settings.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import statistics
import sys
import time
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[2] / "backend")]

import judge  # noqa: E402
from corpus import connect, load_docs  # noqa: E402
from methods import Retriever, rrf, strip_budget  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402

METHODS = ["K0 keyword (sentence)", "K1 assistant today", "K2 keyword+synonyms"]
VECTOR_METHODS = ["V vector only", "H1 RRF(K2, V)", "H2 rerank K1 by V", "H3 category-V else H1"]
REPEATS = 3


def engine() -> Any:
    url = "postgresql+psycopg://{u}:{p}@{h}:{port}/{db}".format(
        u=os.environ["POSTGRES_MIGRATION_USER"],
        p=os.environ["POSTGRES_MIGRATION_PASSWORD"],
        h=os.environ["POSTGRES_HOST"],
        port=os.environ["POSTGRES_PORT"],
        db=os.environ["POSTGRES_DB"],
    )
    return create_engine(url)


def cmd_export(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    with connect() as conn:
        docs = load_docs(conn)
    (out / "corpus.json").write_text(json.dumps({str(d.id): d.embedding_text() for d in docs}))
    data = json.loads((HERE / "queries.json").read_text())
    for q in data["queries"]:
        q["embed_text"] = " ".join(strip_budget(q["text"]).split())
    (out / "queries.json").write_text(json.dumps(data))
    print(f"exported {len(docs)} documents and {len(data['queries'])} queries to {out}")


def cmd_load(emb_file: Path, table: str) -> None:
    emb = json.loads(emb_file.read_text())
    admin = {
        "host": os.environ["POSTGRES_HOST"],
        "port": int(os.environ["POSTGRES_PORT"]),
        "dbname": os.environ["POSTGRES_DB"],
        "user": "postgres",
        "password": os.environ["BENCH_ADMIN_PASSWORD"],
        "autocommit": True,
    }
    import psycopg

    with psycopg.connect(**admin) as conn:
        conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
        conn.execute("CREATE SCHEMA IF NOT EXISTS bench AUTHORIZATION eshop_migrator")
        conn.execute(f"DROP TABLE IF EXISTS bench.{table}")
        conn.execute(
            f"CREATE TABLE bench.{table} (product_id bigint PRIMARY KEY, embedding vector({emb['dim']}) NOT NULL)"
        )
        conn.execute(f"GRANT SELECT ON bench.{table} TO eshop_migrator")
        with conn.cursor() as cur:
            for pid, vec in zip(emb["ids"], emb["doc_vectors"], strict=True):
                cur.execute(
                    f"INSERT INTO bench.{table} VALUES (%s, %s::vector)",
                    (int(pid), "[" + ",".join(f"{x:.6f}" for x in vec) + "]"),
                )
        size = conn.execute(f"SELECT pg_total_relation_size('bench.{table}')").fetchone()
    print(
        f"loaded {len(emb['ids'])} vectors into bench.{table}; table bytes {size[0] if size else '?'}"
    )


def mean(values: list[float]) -> float:
    clean = [v for v in values if not math.isnan(v)]
    return statistics.fmean(clean) if clean else math.nan


def evaluate(ranked: dict[str, list[int]], grades: dict[str, dict[int, int]]) -> dict[str, float]:
    ids = [q for q in ranked if any(g == 2 for g in grades[q].values())]
    return {
        "recall@10": mean([judge.recall_at_k(ranked[q], grades[q]) for q in ids]),
        "ndcg@10": mean([judge.ndcg_at_k(ranked[q], grades[q]) for q in ids]),
        "mrr": mean([judge.mrr(ranked[q], grades[q]) for q in ids]),
        "queries": float(len(ids)),
    }


def paired_ci(
    a: dict[str, list[int]], b: dict[str, list[int]], grades: dict[str, dict[int, int]], metric: Any
) -> dict[str, float]:
    """Mean difference a-b over the queries with relevant products, with a 95% paired bootstrap
    interval (2,000 resamples, fixed seed)."""
    import random

    ids = [q for q in a if any(g == 2 for g in grades[q].values())]
    diff = [metric(a[q], grades[q]) - metric(b[q], grades[q]) for q in ids]
    rng = random.Random(20261217)
    means = sorted(statistics.fmean(rng.choices(diff, k=len(diff))) for _ in range(2000))
    return {"mean": statistics.fmean(diff), "lo": means[49], "hi": means[1949]}


def timed(fn: Any) -> tuple[Any, float]:
    best = math.inf
    result = None
    for _ in range(REPEATS):
        start = time.perf_counter()
        result = fn()
        best = min(best, (time.perf_counter() - start) * 1000)
    return result, best


def cmd_run(embeddings: list[tuple[Path, str]], out: Path) -> None:
    data = json.loads((HERE / "queries.json").read_text())
    queries = data["queries"]
    with connect() as conn:
        docs = load_docs(conn)
        cats = conn.execute(
            "SELECT c.slug, c.name, p.slug FROM categories c LEFT JOIN categories p ON p.id = c.parent_id"
        ).fetchall()
    retriever = Retriever(engine(), docs, [tuple(c) for c in cats])  # type: ignore[arg-type]
    by_id = {d.id: d for d in docs}
    grades = {
        q["id"]: {d.id: judge.grade(d, q) for d in docs if judge.grade(d, q) > 0} for q in queries
    }
    for q in queries:  # guard: every judged query needs relevant products
        assert sum(g == 2 for g in grades[q["id"]].values()) >= 1, q["id"]
    ranked: dict[str, dict[str, list[int]]] = {m: {} for m in METHODS}
    lat: dict[str, list[float]] = {m: [] for m in METHODS}
    base = {
        "K0 keyword (sentence)": retriever.keyword_raw,
        "K1 assistant today": retriever.assistant,
        "K2 keyword+synonyms": retriever.keyword_synonyms,
    }
    for q in queries:
        for name, fn in base.items():
            ids, ms = timed(lambda fn=fn, q=q: fn(q))
            ranked[name][q["id"]] = ids[: judge.K]
            lat[name].append(ms)
    report: dict[str, Any] = {
        "queries_version": data["version"],
        "catalog": data["catalog"],
        "models": {},
    }
    leaks = 0
    for emb_file, table in embeddings:
        emb = json.loads(emb_file.read_text())
        qvec = dict(zip(emb["query_ids"], emb["query_vectors"], strict=True))
        embed_ms = dict(zip(emb["query_ids"], emb["query_embed_ms"], strict=True))
        res: dict[str, dict[str, list[int]]] = {m: {} for m in VECTOR_METHODS}
        vlat: dict[str, list[float]] = {m: [] for m in VECTOR_METHODS}
        for q in queries:
            v, b = qvec[q["id"]], q["budget_usd"]

            def run_v() -> list[int]:
                return retriever.vector(table, v, b)

            def run_h1() -> list[int]:
                return rrf(retriever.keyword_synonyms(q)[:50], run_v())

            def run_h2() -> list[int]:
                k1 = retriever.assistant(q)
                return retriever.vector(table, v, b, only=k1) if k1 else []

            def run_h3() -> list[int]:
                cat = retriever.inferred_category(q)
                return (
                    retriever.vector(table, v, b, categories=retriever.subtree[cat])
                    if cat
                    else run_h1()
                )

            for name, fn in zip(VECTOR_METHODS, (run_v, run_h1, run_h2, run_h3), strict=True):
                ids, ms = timed(fn)
                res[name][q["id"]] = ids[: judge.K]
                vlat[name].append(ms + embed_ms[q["id"]])
                leaks += sum(not judge.passes_filters(by_id[i], q) for i in ids)
        report["models"][emb["model"]] = {
            "table": table,
            "dim": emb["dim"],
            "metrics": {m: evaluate(res[m], grades) for m in VECTOR_METHODS},
            "latency_ms": {
                m: {"p50": judge.percentile(vlat[m], 0.5), "p95": judge.percentile(vlat[m], 0.95)}
                for m in VECTOR_METHODS
            },
            "query_embed_ms": {
                "p50": judge.percentile(emb["query_embed_ms"], 0.5),
                "p95": judge.percentile(emb["query_embed_ms"], 0.95),
            },
            "index_seconds": emb["index_seconds"],
            "load_seconds": emb["load_seconds"],
            "rss_mb_after_load": emb["rss_mb_after_load"],
            "rss_mb_peak": emb["rss_mb_peak"],
            "weights": emb["weights"],
            "per_kind": {
                kind: {
                    m: evaluate(
                        {q["id"]: res[m][q["id"]] for q in queries if q["kind"] == kind}, grades
                    )
                    for m in VECTOR_METHODS
                }
                for kind in sorted({q["kind"] for q in queries})
            },
            "top10": {
                m: {qid: [by_id[i].slug for i in ids] for qid, ids in res[m].items()}
                for m in VECTOR_METHODS
            },
            "paired_vs": {
                f"{m} minus {other}": {
                    name: paired_ci(res[m], ranked[other], grades, fn)
                    for name, fn in (("recall@10", judge.recall_at_k), ("ndcg@10", judge.ndcg_at_k))
                }
                for m in ("V vector only", "H3 category-V else H1")
                for other in METHODS[1:]
            },
        }
    for name in METHODS:
        for q in queries:
            leaks += sum(not judge.passes_filters(by_id[i], q) for i in ranked[name][q["id"]])
    report["keyword"] = {
        "metrics": {m: evaluate(ranked[m], grades) for m in METHODS},
        "latency_ms": {
            m: {"p50": judge.percentile(lat[m], 0.5), "p95": judge.percentile(lat[m], 0.95)}
            for m in METHODS
        },
        "per_kind": {
            kind: {
                m: evaluate(
                    {q["id"]: ranked[m][q["id"]] for q in queries if q["kind"] == kind}, grades
                )
                for m in METHODS
            }
            for kind in sorted({q["kind"] for q in queries})
        },
        "top10": {
            m: {qid: [by_id[i].slug for i in ids] for qid, ids in ranked[m].items()}
            for m in METHODS
        },
    }
    report["filter_violations"] = leaks
    report["queries"] = len(queries)
    report["relevant_counts"] = {
        q["id"]: sum(g == 2 for g in grades[q["id"]].values()) for q in queries
    }
    out.write_text(json.dumps(report, indent=1))
    print(f"report written to {out}; filter violations: {leaks}")


def cmd_scale(emb_file: Path, count: int) -> None:
    """Exact scan versus HNSW over `count` synthetic unit vectors with a price filter."""
    import random

    import psycopg

    emb = json.loads(emb_file.read_text())
    dim, rng = emb["dim"], random.Random(20261217)
    admin = {
        "host": os.environ["POSTGRES_HOST"],
        "port": int(os.environ["POSTGRES_PORT"]),
        "dbname": os.environ["POSTGRES_DB"],
        "user": "postgres",
        "password": os.environ["BENCH_ADMIN_PASSWORD"],
        "autocommit": True,
    }
    out: dict[str, Any] = {"vectors": count, "dim": dim}
    with psycopg.connect(**admin) as conn:
        conn.execute("DROP TABLE IF EXISTS bench.scale")
        conn.execute(
            f"CREATE TABLE bench.scale (id int PRIMARY KEY, price_cents int, embedding vector({dim}))"
        )
        base = emb["doc_vectors"]
        with conn.cursor().copy("COPY bench.scale FROM STDIN") as copy:
            for i in range(count):  # real document vectors plus noise: realistic clustering
                v = [x + rng.gauss(0, 0.05) for x in base[i % len(base)]]
                norm = math.sqrt(sum(x * x for x in v))
                copy.write_row(
                    (
                        i,
                        rng.randint(1000, 300000),
                        "[" + ",".join(f"{x / norm:.5f}" for x in v) + "]",
                    )
                )
        conn.execute("ANALYZE bench.scale")

        def run(label: str) -> None:
            lat = []
            for n in range(200):
                q = (
                    "["
                    + ",".join(
                        f"{x:.5f}" for x in emb["query_vectors"][n % len(emb["query_vectors"])]
                    )
                    + "]"
                )
                start = time.perf_counter()
                rows = conn.execute(
                    "SELECT id FROM bench.scale WHERE price_cents <= 120000 "
                    "ORDER BY embedding <=> %s::vector LIMIT 10",
                    (q,),
                ).fetchall()
                lat.append((time.perf_counter() - start) * 1000)
                assert rows
            out[label] = {"p50": judge.percentile(lat, 0.5), "p95": judge.percentile(lat, 0.95)}

        run("exact_ms")
        start = time.perf_counter()
        conn.execute(
            "CREATE INDEX ix_scale_hnsw ON bench.scale USING hnsw (embedding vector_cosine_ops)"
        )
        out["hnsw_build_seconds"] = time.perf_counter() - start
        conn.execute("SET hnsw.iterative_scan = relaxed_order")
        run("hnsw_ms")
        size = conn.execute(
            "SELECT pg_relation_size('bench.scale'), pg_relation_size('bench.ix_scale_hnsw')"
        ).fetchone()
        out["table_bytes"], out["hnsw_index_bytes"] = size if size else (0, 0)
        out["pgvector_version"] = (
            conn.execute("SELECT extversion FROM pg_extension WHERE extname='vector'").fetchone()
            or ["?"]
        )[0]
        conn.execute("DROP TABLE bench.scale")
    print(json.dumps(out, indent=1))


def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("export").add_argument("--out", type=Path, required=True)
    load = sub.add_parser("load")
    load.add_argument("--emb", type=Path, required=True)
    load.add_argument("--table", required=True)
    run = sub.add_parser("run")
    run.add_argument("--emb", action="append", required=True, help="FILE:TABLE")
    run.add_argument("--out", type=Path, required=True)
    sub.add_parser("synonyms").add_argument("--out", type=Path, required=True)
    scale = sub.add_parser("scale")
    scale.add_argument("--emb", type=Path, required=True)
    scale.add_argument("--count", type=int, default=10000)
    args = parser.parse_args()
    if args.cmd == "synonyms":
        from bench_synonyms import main as synonyms_main

        synonyms_main(args.out)
    elif args.cmd == "scale":
        cmd_scale(args.emb, args.count)
    elif args.cmd == "export":
        cmd_export(args.out)
    elif args.cmd == "load":
        cmd_load(args.emb, args.table)
    else:
        pairs = [(Path(a.split(":")[0]), a.split(":")[1]) for a in args.emb]
        cmd_run(pairs, args.out)


if __name__ == "__main__":
    main()
