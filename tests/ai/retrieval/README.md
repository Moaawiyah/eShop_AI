# Semantic retrieval benchmark (SHOP-072)

Offline tooling behind ADR-0023 and `docs/evaluations/semantic-retrieval-2026-12.md`. It is
**not** part of CI and not collected by pytest (no `test_*` files): it needs a pgvector
database and downloaded model weights. Nothing here is imported by the application, and the
project dependencies are unchanged (`fastembed` runs only in a temporary virtual environment).

| File | Purpose |
|---|---|
| `queries.json` | 52 fixed queries (`retrieval-queries-1`) with categories, spec conditions and optional budget; relevance is derived from catalog data |
| `corpus.py` | reads the active demo products and builds the embedding text (trusted fields only, no reviews) |
| `judge.py` | relevance grades, Recall@10, nDCG@10, MRR, percentiles |
| `methods.py` | K0, K1, K2, vector and hybrid methods; budget and availability filters in the same SQL |
| `synonyms.py` | the curated glossary used by option (a) |
| `embed.py` | embedding step (needs `fastembed`; run it with `python -I` in a temporary venv) |
| `bench.py` | `export`, `load`, `run`, `scale` commands |

Run it as described in the evaluation report ("Reproduce"). Use your own throwaway
`pgvector/pgvector:pg18-trixie` container and `eshop_test` database; `load` and `scale`
create a scratch schema `bench` and need the superuser password in `BENCH_ADMIN_PASSWORD`.
Catalog text never leaves the machine; only the one-time weights download uses the network.
Lint: `cd backend && uv run ruff check ../tests/ai && uv run ruff format --check ../tests/ai`.
