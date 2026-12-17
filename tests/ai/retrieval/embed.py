"""Embedding step of the SHOP-072 benchmark. Needs `fastembed` (not a project dependency).

Run it with an interpreter that has fastembed installed, in isolated mode:
    python -I embed.py --model BAAI/bge-small-en-v1.5 --cache /path/to/models \
        --corpus corpus.json --queries queries.json --out out/bge-small.json

Reads documents and queries produced by `bench.py export`; writes vectors and timings.
Downloading the weights (first run only) is the one outbound network use; catalog text is
never sent anywhere: fastembed runs the ONNX model locally.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import resource
import sys
import time
from pathlib import Path

from fastembed import TextEmbedding


def rss_mb() -> float:
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak / (1024 * 1024) if sys.platform == "darwin" else peak / 1024


def current_rss_mb() -> float:
    import os
    import subprocess

    out = subprocess.run(
        ["ps", "-o", "rss=", "-p", str(os.getpid())], capture_output=True, text=True
    )
    return int(out.stdout.strip()) / 1024


def weight_files(cache: Path) -> list[dict[str, object]]:
    files = []
    for path in sorted(cache.rglob("snapshots/*/*")):  # symlinks resolve to the blobs
        if path.is_file() and path.stat().st_size > 0:
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            files.append(
                {
                    "file": str(path.relative_to(cache)),
                    "bytes": path.stat().st_size,
                    "sha256": digest,
                }
            )
    return files


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", required=True)
    parser.add_argument("--cache", required=True)
    parser.add_argument("--corpus", required=True)
    parser.add_argument("--queries", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    corpus = json.loads(Path(args.corpus).read_text())
    queries = json.loads(Path(args.queries).read_text())["queries"]
    rss_before = current_rss_mb()
    start = time.perf_counter()
    model = TextEmbedding(model_name=args.model, cache_dir=args.cache)
    list(model.embed(["warm-up"]))
    load_s = time.perf_counter() - start
    rss_loaded = current_rss_mb()
    ids = list(corpus)
    start = time.perf_counter()
    doc_vectors = [v.tolist() for v in model.embed([corpus[i] for i in ids], batch_size=32)]
    index_s = time.perf_counter() - start
    latencies = []
    query_vectors = []
    for _ in range(3):  # three passes; the first fills caches, all are reported
        latencies, query_vectors = [], []
        for q in queries:
            t = time.perf_counter()
            query_vectors.append(next(iter(model.query_embed(q["embed_text"]))).tolist())
            latencies.append((time.perf_counter() - t) * 1000)
    result = {
        "model": args.model,
        "dim": len(doc_vectors[0]),
        "load_seconds": load_s,
        "index_seconds": index_s,
        "docs": len(ids),
        "rss_mb_before_load": rss_before,
        "rss_mb_after_load": rss_loaded,
        "rss_mb_peak": rss_mb(),
        "query_embed_ms": latencies,
        "ids": ids,
        "doc_vectors": doc_vectors,
        "query_ids": [q["id"] for q in queries],
        "query_vectors": query_vectors,
        "weights": weight_files(Path(args.cache)),
    }
    Path(args.out).write_text(json.dumps(result))
    print(f"{args.model}: dim={result['dim']} load={load_s:.2f}s index={index_s:.2f}s")


if __name__ == "__main__":
    main()
