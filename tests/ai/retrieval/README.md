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
| `bench.py` | `export`, `load`, `run`, `scale` commands, and `synonyms` (SHOP-077) |
| `queries_v2.json` | `retrieval-queries-2` (SHOP-077): the 52 queries plus 31 new ones, with a `tuning` / `heldout` `split` (the glossary may be tuned on `tuning` only) |
| `queries_storefront.json` | `storefront-queries-1`: 28 short storefront queries (8 controls without glossary words) |
| `prod.py`, `bench_synonyms.py` | SHOP-077: run the production code (`ProductListing`, the assistant's category resolution and the search glossary) and report Recall, Precision, nDCG, MRR and latency per split; needs only the seeded demo catalog (no pgvector, no weights) |

`bench.py synonyms` (SHOP-077, `docs/evaluations/search-synonyms-2026-12.md`) needs only a database with
the seeded demo catalog and the app's `POSTGRES_*` variables (`PYTHONPATH=. uv run python
../tests/ai/retrieval/bench.py synonyms --out FILE` from `backend/`).

Run the vector benchmark as described in the evaluation report ("Reproduce"). Use your own throwaway
`pgvector/pgvector:pg18-trixie` container and `eshop_test` database; `load` and `scale`
create a scratch schema `bench` and need the superuser password in `BENCH_ADMIN_PASSWORD`.
Catalog text never leaves the machine; only the one-time weights download uses the network.
Lint: `cd backend && uv run ruff check ../tests/ai && uv run ruff format --check ../tests/ai`.
