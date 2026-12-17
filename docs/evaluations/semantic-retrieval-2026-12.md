# Semantic Retrieval Evaluation (SHOP-072)

Evidence for ADR-0023. Raw numbers: `semantic-retrieval-2026-12.json` (same directory).
Benchmark code: `tests/ai/retrieval/` (not run in CI: it needs a pgvector database and
model weights). Outcome: semantic retrieval is **deferred**.

## Setup

| Item | Value |
|---|---|
| Date | 2026-12-17 |
| Base commit | 94e3741 (`origin/main`) plus the SHOP-072 branch |
| Hardware | Apple M3, 8 cores, 16 GB RAM, macOS (arm64); PostgreSQL 18.7 and pgvector in Docker (aarch64) |
| Software | Python 3.13.13, fastembed 0.10.0, onnxruntime 1.32.0, pgvector extension from `pgvector/pgvector:pg18-trixie` (digest `sha256:63e9cea029fb69c2afb405eadc3e39e40d0619028d7745d203c04fd3352d3f2d`) |
| Catalog | demo catalog (seed 20261216): 530 active products, 27 leaf categories |
| Query set | `tests/ai/retrieval/queries.json`, version `retrieval-queries-1`: 52 queries (18 paraphrase, 24 use-case, 6 lexical, 4 typo) |
| Relevance | derived from catalog data only. Grade 2: in the query's categories and meets every spec condition; grade 1: in a category but fails a condition; otherwise 0. Budget and availability (in or low stock) filter every method and the judgements. |
| Metrics | Recall@10 (hits divided by min(10, relevant products)), nDCG@10 (gains 2^g-1), MRR@10. All 52 queries have at least one relevant product. |

Methods:

| Id | Method |
|---|---|
| K0 | Today's keyword search (ADR-0011, all terms must match) on the whole sentence |
| K1 | The assistant today: the deterministic mock intent parser's category (else slug-word inference), rating order; no category means keyword search on the intent's keywords |
| K2 | Option (a): K0's SQL with OR matching over the words plus a 36-entry synonym glossary |
| V | Option (b): cosine order of the filtered products, bge-small-en-v1.5 (or MiniLM) |
| H1 | RRF (k = 60) of K2 and V |
| H2 | K1's candidates reordered by V (never adds products) |
| H3 | V inside the inferred category, else H1 |

Embedding text: name, brand, category, description and specification labels and values
(no reviews). The vector methods apply budget, availability, category and candidate filters
inside the same SQL statement as the `<=>` order.

## Quality (52 queries)

| Method | Recall@10 | nDCG@10 | MRR |
|---|---|---|---|
| K0 keyword, sentence | 0.116 | 0.127 | 0.168 |
| K1 assistant today | 0.388 | 0.491 | 0.554 |
| K2 synonyms (a) | 0.543 | 0.616 | 0.666 |
| V bge-small | 0.561 | 0.678 | 0.773 |
| H1 bge-small | 0.591 | 0.681 | 0.736 |
| H2 bge-small | 0.437 | 0.535 | 0.584 |
| H3 bge-small | 0.549 | 0.663 | 0.701 |
| V MiniLM-L6-v2 | 0.566 | 0.666 | 0.744 |
| H1 MiniLM-L6-v2 | 0.555 | 0.643 | 0.678 |
| H2 MiniLM-L6-v2 | 0.455 | 0.539 | 0.595 |
| H3 MiniLM-L6-v2 | 0.538 | 0.642 | 0.678 |

Paired bootstrap, mean difference with 95% interval (2,000 resamples, fixed seed), bge-small:

| Comparison | Recall@10 | nDCG@10 |
|---|---|---|
| V minus K1 | +0.173 (+0.085 to +0.261) | +0.187 (+0.092 to +0.281) |
| V minus K2 | +0.018 (-0.094 to +0.130) | +0.062 (-0.043 to +0.167) |
| H3 minus K1 | +0.161 (+0.082 to +0.246) | +0.172 (+0.095 to +0.254) |
| H3 minus K2 | +0.006 (-0.096 to +0.105) | +0.047 (-0.056 to +0.143) |

Recall@10 by query kind (bge-small):

| Kind (queries) | K1 | K2 | V | H1 | H3 |
|---|---|---|---|---|---|
| paraphrase (18) | 0.419 | 0.630 | 0.647 | 0.692 | 0.581 |
| use-case (24) | 0.392 | 0.394 | 0.523 | 0.468 | 0.488 |
| lexical (6) | 0.392 | 0.793 | 0.530 | 0.737 | 0.633 |
| typo (4) | 0.225 | 0.675 | 0.450 | 0.650 | 0.650 |

Reading: vector retrieval gives a clear gain over the assistant today and ranks first by
MRR (0.773). The advantage over a curated synonym glossary is small and statistically
indistinguishable from zero overall; it shows only on use-case queries. Vectors are weaker
than keywords on exact tokens (lexical, typo), so a vector-only design would regress them.
K2 is optimistic (its glossary was written knowing the query vocabulary; it is not in
production). The 24 use-case queries score 0.39 for both K1 and K2: neither understands
"for video editing". Filters held in every method: 0 filter violations over all queries.

## Latency, indexing and resources

| Measure | bge-small-en-v1.5 | all-MiniLM-L6-v2 |
|---|---|---|
| Query embedding p50 / p95 | 2.4 / 3.2 ms | 1.3 / 1.8 ms |
| V query end to end (SQL + embedding) p50 / p95 | 3.7 / 4.5 ms | 2.6 / 3.4 ms |
| H1 (keyword + vector) p50 / p95 | 39.9 / 49.1 ms | 38.8 / 49.2 ms |
| Indexing 530 products | 7.8 s | 3.5 s |
| Model load (warm cache, incl. first inference) | 0.07 s | 0.07 s |
| RSS before / after load / peak | 78 / 274 / 322 MB | 78 / 237 / 286 MB |
| Weights file | 66.5 MB | 90.4 MB |

Keyword latency (p50 / p95): K0 15.0 / 18.2 ms; K1 1.3 / 15.4 ms; K2 35.0 / 44.7 ms.
At 10,000 synthetic vectors (real vectors plus noise, 384 dimensions, price filter): exact
scan p50 1.8 / p95 3.0 ms; HNSW p50 0.6 / p95 1.1 ms; HNSW build 1.0 s; table 16.4 MB,
index 20.5 MB. At 530 products an index is unnecessary. Indexing 10,000 products is
extrapolated at about 150 s (bge-small, this hardware).

Install and image size:

| Item | Size |
|---|---|
| `fastembed` and its 13 new packages, Linux arm64 installed (`pip install --target`) | 169 MB (onnxruntime 63, numpy 39 + 25 libs, tokenizers 12, hf-xet 12, huggingface-hub 8) |
| Linux x86_64 wheels (compressed) | onnxruntime 27.8, numpy 15.7, hf-xet 4.4, tokenizers 3.4 MB |
| Current backend image | 326 MB (local `eshop-ai-backend` image); idle backend container 44 MB RSS |
| PostgreSQL image | `postgres:18.7-trixie` 701 MB; `pgvector/pgvector:pg18-trixie` 716 MB (+15 MB), both PostgreSQL 18.7 |
| Mac venv (all 29 packages incl. already-present ones) | 148 MB |

New packages and licences (read from package metadata): fastembed Apache-2.0, onnxruntime
MIT, numpy BSD-3-Clause (with bundled 0BSD, MIT, Zlib components), tokenizers Apache-2.0
(classifier), huggingface-hub Apache-2.0, hf-xet Apache-2.0, protobuf BSD-3-Clause,
flatbuffers Apache-2.0, fsspec BSD-3-Clause, filelock MIT, tqdm MPL-2.0 AND MIT, loguru MIT,
mmh3 MIT, py-rust-stemmers MIT (licence file).
`pip-audit` was not run: nothing was added to the project lock.

## Model weights provenance

Downloaded once, by `fastembed`, from Hugging Face into a throwaway cache outside the repository.
No catalog data was sent anywhere; embedding ran locally.

| Model | Source | Licence | File | SHA-256 |
|---|---|---|---|---|
| BAAI/bge-small-en-v1.5 (quantized ONNX) | `https://huggingface.co/Qdrant/bge-small-en-v1.5-onnx-Q`, revision `aa8f8b060edb00e03bfdd08813a2949946c8ba55` | MIT | `model_optimized.onnx`, 66,465,124 B | `51f1bd0addd6e859e42c2c8021a5e5461385bb676a649f4b269aa445449f2431` |
| sentence-transformers/all-MiniLM-L6-v2 (ONNX) | `https://huggingface.co/Qdrant/all-MiniLM-L6-v2-onnx`, revision `d13954661f83248295ba75c1ed411eef3b7b936e` | Apache-2.0 | `model.onnx`, 90,387,630 B | `bbd7b466f6d58e646fdc2bd5fd67b2f5e93c0b687011bd4548c420f7bd46f0c5` |

Both are third-party ONNX conversions of the original models (ONNX is a protobuf graph, not
a Python pickle, which limits the code-execution risk). The licences are those declared by
the `fastembed` model registry; a real adoption must re-check them on the repository pages.

## Limitations

- Synthetic catalog: 470 of 530 products have a templated description ("... is a synthetic
  demo product with cpu ..."), so semantic signal comes mostly from names, categories and
  specification text. Results on a real catalog are unknown.
- Relevance is rule-derived from specifications; it rewards category and attribute
  understanding, not subjective taste. Query phrasing and rules were authored by the same
  engineer as the glossary.
- 52 queries: differences under about 10 points are inside the bootstrap interval.
- K1 uses the deterministic mock intent parser (as in CI); a real model would classify
  categories better and shrink the gap to the vector methods.
- Latency is measured on a laptop with 8 cores, not on the reference environment PE-1.
- The Linux x86_64 installed size was not measured (arm64 was); x86_64 wheels are larger.

## Reproduce

```bash
# 1. throwaway database with pgvector (do not reuse project containers)
docker run -d --name m6h_pgv -e POSTGRES_PASSWORD=<local> -p 127.0.0.1:55691:5432 pgvector/pgvector:pg18-trixie
# create the roles and eshop_test as in docs/DEVELOPMENT.md, then, from backend/:
uv run alembic upgrade head          # POSTGRES_* of that database, POSTGRES_DB=eshop_test
# seed the demo catalog with CatalogSeeder (see tests/ai/conftest.py), then:
uv run python ../tests/ai/retrieval/bench.py export --out /tmp/retrieval
# 2. embeddings, in a temporary venv that has fastembed (not the project environment)
python -I ../tests/ai/retrieval/embed.py --model BAAI/bge-small-en-v1.5 --cache /tmp/models \
  --corpus /tmp/retrieval/corpus.json --queries /tmp/retrieval/queries.json --out /tmp/retrieval/bge.json
# 3. load vectors and measure
BENCH_ADMIN_PASSWORD=<local> uv run python ../tests/ai/retrieval/bench.py load --emb /tmp/retrieval/bge.json --table emb_bge
uv run python ../tests/ai/retrieval/bench.py run --emb /tmp/retrieval/bge.json:emb_bge --out /tmp/retrieval/report.json
BENCH_ADMIN_PASSWORD=<local> uv run python ../tests/ai/retrieval/bench.py scale --emb /tmp/retrieval/bge.json
```

Details and file roles: `tests/ai/retrieval/README.md`.
