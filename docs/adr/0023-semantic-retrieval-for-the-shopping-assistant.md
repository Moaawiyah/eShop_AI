# ADR-0023: Semantic Retrieval for the Shopping Assistant

| Field | Value |
|---|---|
| Status | Accepted (decision: defer) |
| Date | 2026-12-17 |
| Deciders | Project owner (accepted 2026-12-17) |
| Jira | SHOP-072 |

## Context

ADR-0020 (decision 13) requires SHOP-072 to evaluate semantic retrieval under its own
ADR. The preferred option is a local, free embedding model integrated with the existing
PostgreSQL, with no standalone vector database. The evaluation must measure quality,
latency and resource use against the keyword baseline, and deferral is allowed when the
work needs paid APIs, an unapproved service or unjustified infrastructure.
FR-SRCH-009 and FR-AI-012 are optional (ADV) requirements.

Today the assistant finds products with deterministic code: a category (the intent
parser's generic category, else slug-word inference), mandatory filters (budget,
availability, brands, attributes) and rating order, or the PostgreSQL full-text plus
`pg_trgm` keyword search of ADR-0011 when no category is found. The keyword search needs
every term to match, so a sentence such as "lightweight laptop for travel" finds nothing.
The vector options below could only ever reorder or add products that already pass the
deterministic filters.

This ADR was written first; the decision below was then taken on the measurements in
`docs/evaluations/semantic-retrieval-2026-12.md` (benchmark: `tests/ai/retrieval/`).

## Options

| Option | Summary |
|---|---|
| (a) | Keep keyword search and improve it: curated synonym and category-alias glossary, OR-ranked keyword matching over the expanded terms (trigram typo tolerance stays). No new dependency. |
| (b) | pgvector in PostgreSQL with a local ONNX embedding model through `fastembed` (bge-small-en-v1.5 or all-MiniLM-L6-v2). Vector order only. |
| (c) | Hybrid: keyword plus vector, fused (reciprocal rank fusion) or vector rerank inside the inferred category. |
| (d) | Defer, and record the evidence. |

`sentence-transformers` was dropped without measurement: it requires torch, which is
unjustified for 530 to 10,000 products.

## Evaluation Criteria and Evidence

Measured on the 530-product demo catalog, 52 fixed queries with relevance derived from
catalog data, budget and availability filters applied to every method
(Recall@10, nDCG@10, MRR; mean of queries with at least one relevant product).

| Method | Recall@10 | nDCG@10 | MRR |
|---|---|---|---|
| K1 assistant today (category or keyword, rating order) | 0.388 | 0.491 | 0.554 |
| K2 option (a): synonyms, OR-ranked keywords | 0.543 | 0.616 | 0.666 |
| V option (b): bge-small vector order, filters in SQL | 0.561 | 0.678 | 0.773 |
| H1 option (c): RRF(K2, V) | 0.591 | 0.681 | 0.736 |
| H3 option (c): vector order inside inferred category, else H1 | 0.549 | 0.663 | 0.701 |

| Criterion | Result |
|---|---|
| Quality against today's assistant | V is +17.3 points Recall@10 and +18.7 nDCG@10 (95% bootstrap interval of the nDCG difference: +9.2 to +28.1). The 10-point threshold is met. |
| Quality against option (a) | V is +1.8 Recall@10 and +6.2 nDCG@10; the interval (-4.3 to +16.7 nDCG) includes zero. The threshold is not met. K2 is an optimistic baseline: its glossary was written knowing the query vocabulary. Use-case queries (24 of 52) are the exception: V 0.523 and 0.657 against K2 0.394 and 0.508. |
| Query latency | End-to-end vector query p95 4.5 ms at 530 products, including a 3.2 ms p95 query embedding; exact scan p95 3.0 ms and HNSW p95 1.1 ms over 10,000 vectors. Well under 100 ms. |
| Dependency weight | `fastembed` adds 13 packages and 169 MB installed (Linux arm64 measured; numpy, onnxruntime, tokenizers, hf-xet). No torch. Licences permissive (Apache-2.0, MIT, BSD-3, MPL-2.0 for tqdm). **Above the 150 MB image-growth limit before the 66 MB model file.** |
| Resident memory | 274 MB after model load (322 MB peak) per process that embeds, against 44 MB for the idle backend container. |
| Indexing | 7.8 s for 530 products (bge-small, 8 cores), about 150 s extrapolated to 10,000; a background job is feasible. |
| Model weights | 66 MB ONNX file hosted on Hugging Face (Qdrant's quantized conversion of BAAI/bge-small-en-v1.5, MIT). An external, third-party-converted artifact; it could be pinned by SHA-256 and revision. CI would need either vendored weights (66 MB in git or a cache) or a fake embedder that never runs the real model. |
| PostgreSQL image | `pgvector/pgvector:pg18-trixie` is 716 MB against 701 MB (+15 MB), same PostgreSQL 18.7. The switch touches Compose, the e2e stack, two CI service containers and the production database plan (RDS supports pgvector). |
| Safety | Filters stay mandatory in every measured method: 0 filter violations across all methods and queries. |

## Decision

**Defer semantic retrieval (option d). Do not add pgvector, an embedding runtime or model
weights now.** Record the evidence, keep the benchmark, and take option (a) as the
next, dependency-free improvement.

Rationale: vector retrieval clearly beats today's assistant, but most of that gain is
available from a curated glossary (option a), and the remaining gain over it is not
significant on this evidence. The price is a 169 MB runtime, a 66 MB third-party weights
artifact to pin and vendor, about 270 MB of memory per embedding process, and a database
image switch across Compose, the e2e stack and the CI service containers. The demo catalog is also a weak test of semantics:
89% of products (generated) have a templated description, so the gain on a real
catalog is unknown. The decision follows the approved criteria of ADR-0020 ("deferred with
documented evidence if it needs ... unjustified infrastructure").

Rules for any later adoption (they bind a superseding ADR):

- Vector similarity only reorders (or adds) products that pass the deterministic filters
  (budget, availability, brands, attributes, status); the filter is part of the same SQL
  statement, never applied to model output afterwards.
- A feature flag, off by default; an `EmbeddingPort` with a deterministic fake for all
  automated tests; CI with no outbound network and no weights download.
- Embeddings are built only from trusted catalog fields (never reviews or other
  user-generated text) by a background job; weights are pinned by revision and SHA-256.
- Expand-only migration; one image switch applied everywhere at once.

## Alternatives Considered

| Alternative | Reason not chosen |
|---|---|
| (b) vector only, now | Gain over option (a) not significant; runtime, weights and image costs exceed the 150 MB limit. |
| (c) hybrid, now | Best Recall@10 (0.591) but only +4.8 points over option (a) and the full cost of (b). Fusion with the keyword list scores below vector order alone on use-case queries (0.468 against 0.523 Recall@10). |
| sentence-transformers | Pulls torch; unjustified. |
| Provider embeddings | Paid API; excluded by ADR-0020. |
| Standalone vector database | Excluded by the owner's requirement. |

## Consequences

**Positive**

- No new dependency, image change, weights supply chain or memory cost.
- The evidence and a reproducible benchmark (`tests/ai/retrieval/`) exist for a later review.

**Negative**

- FR-SRCH-009 and FR-AI-012 stay unimplemented; the assistant cannot answer free-form
  use-case queries semantically (use-case queries score 0.39 Recall@10 today).
- Option (a) was a follow-up task; see "Implementation of option (a)" below.

## Implementation of option (a)

Implemented on 2026-12-17 after the owner approved option (a) as the follow-up; the decision to
defer semantic retrieval (option d) is unchanged. Evidence:
`docs/evaluations/search-synonyms-2026-12.md`.

- **Glossary.** `backend/app/modules/catalog/search_glossary_data.py` (versioned, `search-glossary-1`:
  70 category aliases, 40 term synonyms) and `search_glossary.py` (bounded lookups). Derived from the
  catalog vocabulary; no customer data, no brand names; synonyms are lowercase `[a-z0-9]` words
  (at most 3 per term, 8 per query, 20 characters), validated at import time.
- **Catalog search.** `ProductListing` expands the keyword query (`expand_synonyms`, default on).
  Every shopper term must still match, as itself or as a synonym; matches of the shopper's own words
  come first in their previous order (an exact name or SKU stays first), synonym-only matches follow.
  Filters, facets and pagination are unchanged: facet counts are computed on the same matched set as
  the list, and queries without glossary words give identical results and facets (tested). No
  migration: the expanded `tsquery` uses the existing GIN index.
- **Assistant.** `resolve.infer_category` reads glossary aliases when the shopper names no category
  (a phrase alias beats a broader literal word); `head_category` and `choose_category` let the head
  noun of the sentence replace an unrelated proposed category (code verifies the proposal, ADR-0022);
  the keyword fallback treats glossary product types as product nouns. The tool schema, budgets,
  Gatekeeper and grounding are unchanged.
- **Result (held-out, 57 queries).** Assistant Recall@10 0.395 to 0.514 (+0.120, interval +0.053 to
  +0.196), nDCG@10 0.464 to 0.588; the optimistic K2 ceiling is 0.543. Customer search: neutral on
  whole sentences, Recall@10 0.34 to 0.78 on short queries that use shopper words (written after the
  glossary), controls unchanged. Search p95 about 25 to 51 ms on a loaded laptop (target 300 ms).
- **Still open.** Use-case queries ("for video editing") stay below 0.5 Recall@10; the reconsideration
  conditions above are unchanged.

## Related Requirements and Tasks

- Requirements: FR-SRCH-009, FR-AI-012 (ADV); NFR-PERF-001, NFR-PERF-007; NFR-AI-003.
- Tasks: SHOP-072; follow-up for option (a) in the assistant's category inference.
- Documents: ADR-0011, ADR-0020 (decision 13), ADR-0022; `docs/ARCHITECTURE.md` section 9;
  `docs/evaluations/semantic-retrieval-2026-12.md`.

## Reconsideration Conditions

- The catalog contains real descriptions, and the benchmark shows at least 10 points of
  Recall@10 or nDCG@10 over option (a) with its confidence interval above zero.
- The assistant's real (non-mock) intent parsing makes the category baseline stronger or
  weaker by a measurable amount (rerun the benchmark).
- The project moves to a pgvector image for another reason (for example RDS), removing the image cost.
- A runtime smaller than 100 MB installed, or vendored weights under an owner-approved
  policy, become available.
