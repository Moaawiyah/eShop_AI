# Synonym and Category-Alias Search Evaluation (ADR-0023 option (a))

Evidence for the implementation of option (a) of ADR-0023. Raw numbers:
`search-synonyms-2026-12.json` (same directory). Benchmark code: `tests/ai/retrieval/`
(`bench.py synonyms`, `bench_synonyms.py`, `prod.py`; not run in CI). It runs the production
code (`ProductListing`, `resolve`, `search_glossary`) against the seeded demo catalog.

## Setup

| Item | Value |
|---|---|
| Date | 2026-12-17 |
| Code commit | `0933638` (`feat(SHOP-077): synonym and category-alias search improvement`, on top of `origin/main` 766b170); the documentation commit that follows changes no code |
| Hardware | Apple M3, 8 cores, 16 GB RAM, macOS (arm64); PostgreSQL 18.7 in Docker. The machine was shared with other agents' containers (load average 7 to 11), so latencies are an upper bound for this laptop, not a reference environment (PE-1) |
| Catalog | demo catalog (seed 20261216): 546 products, 530 active, 27 leaf categories |
| Glossary | `search-glossary-1`: 70 category aliases, 40 term synonyms (`backend/app/modules/catalog/search_glossary_data.py`) |
| Query set | `queries_v2.json`, version `retrieval-queries-2`: 83 queries = the 52 queries of `retrieval-queries-1` plus 31 new ones (RQ-101 to RQ-131) |
| Storefront set | `queries_storefront.json`, version `storefront-queries-1`: 28 short queries (20 with glossary words, 8 controls), written after the glossary |
| Relevance | unchanged from ADR-0023: derived from catalog data (grade 2 in the query's categories and meets every condition; grade 1 in a category but fails a condition). Budget and availability (in or low stock) filter every method |
| Metrics | Recall@10 (hits over min(10, relevant)), Precision@10 (fully relevant products in the top 10, over 10: capped below 1 when fewer than 10 exist), nDCG@10 (gains 2^g-1), MRR@10; means over queries with at least one relevant product (all 83) |

### Tuning and held-out split

The split was fixed before the glossary was written, and the glossary was tuned on the
**tuning** split only.

| Split | Queries | Content |
|---|---|---|
| tuning | 26 | queries of `retrieval-queries-1`: within each kind, in file order, the 1st, 3rd, 5th... |
| held-out | 57 | the 2nd, 4th... of `retrieval-queries-1` (26) plus 31 **new** queries (RQ-101 to RQ-131) |

The 31 new queries (paraphrase 12, use-case 11, lexical 4, typo 4; 3 with a budget) were written and
frozen **before** any glossary data was written, with relevance derived from catalog categories and
specification values only. Procedure: the held-out query texts were never printed while tuning (only
the tuning queries and the aggregate held-out numbers were looked at). Disclosures: the author had
already read the K2 glossary of the earlier benchmark (`synonyms.py`) and the vocabulary of the catalog
(both legitimate sources), and, after writing the 31 new queries, knows their wording; words whose only
motivation was a held-out query ("telly", "cans") were left out. The three structural rules below
(head noun, phrase aliases beat broader words, glossary aliases) were motivated by failures of the
tuning queries only.

### Methods

| Id | Method |
|---|---|
| K0 | Customer keyword search before this change (ADR-0011: every term must match), whole sentence |
| K1 | Assistant before this change: category from the mock intent parser, else literal slug-word inference; rating order; no category means keyword search on `query_words` |
| K2 | Option (a) as simulated in ADR-0023: benchmark glossary of 36 entries written knowing the 52 queries, OR-ranked keywords (**optimistic**) |
| P0 | `ProductListing` with expansion off (equals K0; a check that the benchmark harness matches) |
| P1 | `ProductListing` (storefront and the assistant's search tool) with synonym expansion on, whole sentence |
| P2 | The assistant after this change: the intent category checked against the head noun of the sentence (`resolve.head_category`, `choose_category`), glossary aliases in `infer_category`, else the keyword query, which the catalog expands |

## Quality

Mean over the queries of each split. Higher is better. Reading K2 as the previous optimistic ceiling.

| Method | Split (queries) | Recall@10 | Precision@10 | nDCG@10 | MRR |
|---|---|---|---|---|---|
| K1 assistant before | tuning (26) | 0.287 | 0.250 | 0.386 | 0.442 |
| K2 benchmark glossary | tuning (26) | 0.474 | 0.388 | 0.555 | 0.609 |
| **P2 assistant after** | tuning (26) | **0.577** | **0.515** | **0.716** | **0.792** |
| K1 assistant before | held-out (57) | 0.395 | 0.335 | 0.464 | 0.507 |
| K2 benchmark glossary | held-out (57) | 0.543 | 0.456 | 0.615 | 0.657 |
| **P2 assistant after** | held-out (57) | **0.514** | **0.437** | **0.588** | **0.615** |
| K1 assistant before | held-out, new queries only (31) | 0.315 | 0.265 | 0.354 | 0.373 |
| K2 benchmark glossary | held-out, new queries only (31) | 0.485 | 0.410 | 0.562 | 0.601 |
| **P2 assistant after** | held-out, new queries only (31) | **0.441** | **0.365** | **0.486** | **0.491** |
| K1 assistant before | held-out, retrieval-queries-1 only (26) | 0.489 | 0.419 | 0.595 | 0.666 |
| **P2 assistant after** | held-out, retrieval-queries-1 only (26) | **0.601** | **0.523** | **0.709** | **0.762** |
| K0 / P0 customer search before | held-out (57) | 0.127 | 0.098 | 0.136 | 0.162 |
| P1 customer search after | held-out (57) | 0.127 | 0.098 | 0.136 | 0.162 |
| P0 / P1 customer search | tuning (26) | 0.095 / 0.110 | 0.058 / 0.073 | 0.114 / 0.124 | 0.173 / 0.173 |

Held-out paired bootstrap (2,000 resamples, fixed seed), mean difference with 95% interval:

| Comparison (held-out, 57 queries) | Recall@10 | nDCG@10 |
|---|---|---|
| P2 minus K1 | +0.120 (+0.053 to +0.196) | +0.123 (+0.056 to +0.200) |
| P2 minus K2 | -0.029 (-0.118 to +0.056) | -0.027 (-0.121 to +0.065) |
| P1 minus P0 | 0.000 (0.000 to 0.000) | 0.000 (0.000 to 0.000) |

Held-out Recall@10 by kind (P2 against K1): paraphrase (21) 0.586 against 0.414; use-case (23) 0.463
against 0.406; lexical (7) 0.495 against 0.366; typo (6) 0.483 against 0.317.

### Storefront-style keyword queries (customer search)

The 57 held-out queries are natural sentences, so they cannot show what synonym expansion does for a
storefront search box (every term must still match, so a sentence with an unmatched word finds
nothing, before and after). The short-query set shows it. It was written **after** the glossary, so
the gain is an upper bound; its controls contain no glossary word.

| Customer search (`/api/v1/search`) | Recall@10 = Precision@10 | nDCG@10 | MRR |
|---|---|---|---|
| 20 queries with glossary words, expansion off | 0.340 | 0.367 | 0.450 |
| 20 queries with glossary words, expansion on | 0.775 | 0.784 | 0.850 |
| 8 controls without glossary words, off and on | 0.8625 | 0.885 | 0.938 |

Controls: the result lists are identical with and without expansion (`storefront_controls_unchanged:
true`). Filter violations over every method and query: **0**.

## Latency

Per request, full production code path (counts, page, facets) on the demo catalog, 1 warm-up and 3
timed runs per query, milliseconds; shared machine, see Setup.

| Path | p50 | p95 | max |
|---|---|---|---|
| Customer search, 83 sentence queries, expansion off (P0) | 26.6 | 49.7 | 121.6 |
| Customer search, 83 sentence queries, expansion on (P1) | 31.3 | 51.0 | 90.0 |
| Customer search, 29 short queries, expansion off | 19.3 | 36.5 | 128.3 |
| Customer search, 29 short queries, expansion on | 18.9 | 24.7 | 35.6 |
| Assistant search step (P2, includes the catalog call when no category is found) | 3.0 | 42.2 | 72.1 |

Search p95 stays at or below about 51 ms, against the 300 ms target (NFR-PERF-001). A second run
(same commit, higher load) gave P1 p95 42.9 ms, P0 p95 51.1 ms and 25.3 / 33.3 ms for short queries on / off.
No migration and no new index were needed: the expanded `to_tsquery` uses the same GIN index on
`products.search_vector` (the prefilter OR-matches the terms and their synonyms).

## Reading

- The assistant gains a significant **+12.0 points of Recall@10 and +12.3 of nDCG@10 on held-out
  queries** against today's assistant (intervals above zero). On the held-out half it reaches 95% of
  K2's Recall@10 (0.514 against 0.543); the difference to K2 is inside the interval. The tuning
  numbers (0.577) are optimistic, as expected; the held-out numbers are the estimate.
- The gain comes mostly from three deterministic rules: the head noun of the sentence decides the
  category when the intent proposes an unrelated one ("a wall charger to power up my laptop"), phrase
  aliases ("flash storage", "power bank") beat a broader literal category word, and aliases
  ("notebook", "cellphone", "earphones") fill in when no category is named.
- Customer search with expansion is neutral on whole sentences and a large gain on short queries
  that use shopper words; queries without glossary words are untouched (identical lists and facets).
- Use-case queries ("for video editing") still score below 0.5: neither a glossary nor keyword
  matching understands them. This is the part that vector retrieval measured better in ADR-0023
  (0.523 Recall@10 for use-case queries).

## Limitations

- Synthetic catalog and mock intent parser: the assistant's category proposal here is the
  deterministic mock's. A real model proposes better categories, which shrinks the gain of the
  head-noun and alias rules for the assistant.
- 57 held-out queries: differences under about 10 points are inside the interval. P2 against K2 is
  not significant in either direction.
- The glossary is hand-curated for the demo catalog vocabulary; a real catalog needs its own review
  (`GLOSSARY_VERSION` must be bumped with every change).
- The storefront-query result was measured on queries written after the glossary (upper bound).
- Latency on a loaded 8-core laptop, not the reference environment.

## Reproduce

```bash
# throwaway PostgreSQL 18 with the roles of docs/DEVELOPMENT.md, a database with the demo catalog
# (alembic upgrade head, then CatalogSeeder), then from backend/ with the POSTGRES_* variables:
PYTHONPATH=. uv run python ../tests/ai/retrieval/bench.py synonyms --out /tmp/search-synonyms.json
```
