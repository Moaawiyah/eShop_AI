# ADR-0011: PostgreSQL-Native Search and Data Access Conventions

| Field | Value |
|---|---|
| Status | Accepted |
| Date | 2026-12-01 |
| Deciders | Project owner |
| Jira | SHOP-021 |

## Context

M2 needs keyword search with typo tolerance and partial terms, facets with
counts, filters and sorting (FR-SRCH-001 to 007) over a catalog of at most
10,000 products (FR-IMP-024). PRD UD-07 lists three options: PostgreSQL
full-text search with trigrams, pgvector for semantic search, or a
dedicated search engine. ADR-0007 already makes PostgreSQL the system of
record and asks for built-in search to be evaluated first. M2 also
introduces the first persistence code, so the session, transaction,
repository, query, index and migration conventions must be fixed before
modules depend on them.

## Decision

**UD-07:** keyword search uses **PostgreSQL full-text search plus
`pg_trgm`**, inside the existing database. No search service is added.
pgvector is not used in M2; semantic retrieval is reconsidered with the AI
work (M6).

Search rules:

- Each product stores a denormalized `search_text` (name, brand, model
  number and key specifications), maintained by the catalog module when a
  product is written, and a generated `search_vector`
  (`to_tsvector('english', search_text)`, stored).
- A query matches when the prefix full-text query (each sanitized term
  with `:*`, combined with AND) matches `search_vector`, **or** when the
  trigram word similarity between the query and `search_text` is at least
  a fixed threshold (typos). Both use GIN indexes.
- Relevance = full-text rank plus trigram word similarity; ties are
  broken by product ID so results are stable.
- Query text is limited in length and term count, and terms are reduced to
  letters and digits before building the `tsquery`; user input never
  reaches `tsquery` syntax or SQL text.
- Facets are computed with SQL `GROUP BY` queries. Each facet's counts
  apply every active filter except the facet's own (values within one
  facet are OR-combined), so selecting an unselected value returns exactly
  the count shown.

Data access rules:

- **Driver and engine:** SQLAlchemy 2.x with psycopg 3 (`postgresql+psycopg`),
  async engine for the application and sync engine for Alembic. One engine
  per process is created by the composition root (`app/bootstrap.py`) and
  disposed on shutdown.
- **Sessions:** one `AsyncSession` per request (FastAPI dependency) or job,
  `expire_on_commit=False`, closed by the dependency.
- **Transactions:** the service method implementing a use case owns the
  boundary (`async with session.begin()`); repositories never commit
  (ARCHITECTURE 3.5 and 3.7). Read-only use cases do not commit.
- **Repositories:** concrete classes per module; a module's tables are
  read and written only by its own repositories. **Documented exception:**
  catalog listing and search queries filter, sort and facet by
  availability, which belongs to `inventory`. `inventory` exposes a
  public, read-only selectable (product ID and availability category) that
  catalog queries may join. `inventory` keeps ownership of the table and
  the availability rule, and exact stock counts never leave it.
- **Queries:** SQLAlchemy Core or ORM expressions with bound parameters
  only. No string-built SQL, and no `text()` with interpolated values.
  Sort keys and filter fields come from allow-lists. A per-connection
  `statement_timeout` limits runaway queries.
- **Indexes:** every foreign key column is indexed; other indexes are
  added only for a stated query pattern, and the migration that adds one
  names the query it serves. Constraint names follow a fixed naming
  convention (`pk_`, `fk_`, `uq_`, `ck_`, `ix_`).
- **Migrations:** Alembic only (NFR-MNT-004), in `backend/migrations/`,
  with one revision per logical change and an explicit downgrade.
  Expand/contract for changes to existing tables (FR-DEV-018). Applied
  revisions are never edited. CI applies upgrade, downgrade to base and
  upgrade again on an empty database, and checks that the models match
  the migrations.
- **Roles:** a migration role owns the schema; the application role has
  only data privileges (`SELECT`, `INSERT`, `UPDATE`, `DELETE`). Tests use
  a separate database whose name must end in `_test`.

## Alternatives Considered

| Alternative | Reason not chosen |
|---|---|
| Dedicated search engine (OpenSearch, Meilisearch, Typesense) | Extra service, synchronization and cost for at most 10,000 products; PostgreSQL meets the requirements |
| pgvector semantic search now | No embedding provider before M6; keyword search is the M2 requirement |
| Full-text search only | No typo tolerance (FR-SRCH-002) |
| Trigram similarity only | Weak ranking and no stemming of multi-word queries |
| `ILIKE '%term%'` | No ranking, no typo tolerance and poor index use |
| asyncpg driver | psycopg 3 serves both the async application and synchronous Alembic with one dependency |
| Facets counted over the fully filtered result | Counts of the other values in a facet become zero after one selection, which prevents multi-select within a facet |

## Consequences

**Positive**

- No new infrastructure; search, facets and data share one transaction
  and one backup.
- Search behaviour is testable against real PostgreSQL in CI.
- The data access conventions apply to every later module.

**Negative**

- Relevance tuning is limited compared with a search engine.
- `search_text` is denormalized and must be rebuilt when a brand or key
  specification changes.
- Facet queries run once per facet; acceptable at the target size and
  measured in SHOP-028.

## Implementation Notes (SHOP-027, 2026-12-01)

These notes record how the decision is implemented; the decision and its
match rule are unchanged.

- Query limits: at most 100 characters; terms are reduced to `[0-9a-z]`,
  deduplicated, at most 8 terms of up to 40 characters. Single letters are
  ignored (they match most of the catalog by prefix); single digits are kept
  for model numbers. A query with no searchable term is rejected with 422.
  English stop words are dropped by `to_tsquery`.
- Match rule thresholds: whole-query `word_similarity` ≥ 0.5.
- Keywords are matched **once per request**. Whole-query trigram similarity
  cannot use an index, so it is evaluated only on rows selected by an
  index-backed prefilter (any term matches by prefix full-text search or by
  per-term trigram similarity ≥ 0.3, the `pg_trgm.word_similarity_threshold`
  set for the read transaction). The ranked product IDs are passed as one
  bound `bigint[]` parameter to the count, page and facet queries. At most the
  10,000 most relevant matches are kept (`MAX_KEYWORD_MATCHES`, equal to the
  deepest page a client may request), so at the PRD catalog scale of 10,000
  products every match is kept and filters, counts and facets are exact. If
  more products match, the cap is applied before every other filter (facet
  counts still equal the filtered results) and the response sets
  `pagination.total_items_capped`, so the UI never presents a truncated total
  as exact. An initial cap of 1,000 was rejected at M2 acceptance (2026-12-02):
  it silently dropped filtered matches (`q=perf&brand=yarfon` returned 13 of
  183 matching products on the performance dataset). Relevance order
  is applied in the application over the ranked IDs (linear), not with
  `array_position` in SQL (quadratic; measured at 354 ms for a query matching
  9,691 products). With the 10,000 cap that query keeps all 9,691 matches at
  p95 151 ms, and `q=perf&brand=yarfon` p95 131 ms (single client, in-process,
  performance dataset perf-v1, 2026-12-05).
- A per-term-only rule (every term must match on its own) was measured and
  rejected: it failed AC-007 for short words with a transposed character.
- Measured on the 10,000-product performance dataset (single client,
  in-process, development machine): keyword search p95 32–110 ms and faceted
  listings p95 26–68 ms, against the 300 ms target of NFR-PERF-001. Before
  matching once per request, a typo query took 528 ms p95.

## Related Requirements and Tasks

- Requirements: FR-SRCH-001 to 007, FR-CAT-010, FR-DEV-018, NFR-MNT-004
- Tasks: SHOP-021, SHOP-023, SHOP-024, SHOP-026, SHOP-027, SHOP-028, SHOP-029
- Documents: `docs/ARCHITECTURE.md` sections 3.4 to 3.7, 7.3 and 7.4; ADR-0007

## Reconsideration Conditions

Revisit if p95 search latency misses the PRD targets on the performance
dataset, if the catalog grows well beyond 10,000 products, or when semantic
search is required (M6).
