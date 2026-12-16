# ADR-0017: Product Data Sources for Import and Synchronization

| Field | Value |
|---|---|
| Status | Accepted |
| Date | 2026-12-16 |
| Deciders | Project owner (accepted at the M5 acceptance, 2026-12-16) |
| Jira | SHOP-051 |

## Context

The catalog needs product data and, optionally, price updates (FR-IMP-001
to 013). NFR-COST-007 allows only free, authorized sources or owner-curated
files; assumption A-07 says no such source is guaranteed. Scraping,
unlicensed catalogs and paid feeds are out of scope. The project is an
educational demo with synthetic data (CLAUDE.md section 3). ADR-0003 already
requires every provider behind a typed port with a deterministic mock. UD-03
asked which sources are authorized.

## Decision

The MVP uses **only local CSV and JSON files, the deterministic demo
dataset, and a seeded price simulator**, all behind the `product_data`
port in `backend/app/integrations/product_data/`. **External adapters are
disabled by default** (the `external_product_sources` flag and each
schedule default to `false`) and a specific external source is enabled only
after the project owner approves it in writing for a named, free source
whose terms permit this use. **No scraping**, no unauthorized endpoints and
no automated crawling of any site, ever.

Rules for the supported sources:

- **Files:** documented schemas, size limit (default 10 MB), safe parsing,
  row-level validation and dry run (FR-IMP-002 to 004, NFR-SEC-011).
- **Price simulator (FR-IMP-013):** deterministic from a seed, produces
  price changes labeled `simulated` in price history and the UI; never
  presented as market data.
- **Mock adapters:** fixture-backed adapters and a local fixture server
  exercise the external-adapter code paths (quotas, `Retry-After`, caching,
  circuit breaker) in tests and demos without network access.

Rules for any future external adapter (checked in review before enabling):

1. A `docs/integrations/<source>.md` page (or section in `docs/`) records
   the source name, official documentation URL, licence and terms of use
   with the date reviewed, the authorization basis, permitted fields and
   uses, redistribution limits, data retention limits, **rate limits and
   quotas**, **attribution text** and where it is displayed, and the owner
   approval reference. The Definition of Done for M5 requires this page.
2. Official API or documented bulk download only; an API key, if any, comes
   from environment variables and is never logged.
3. Gatekeeper enforces the documented quota with a safety margin; the
   adapter honours `Retry-After`, caches responses with a TTL (FR-IMP-018,
   019) and denies the call (does not merely report) when the quota or the
   flag is off.
4. Responses are untrusted: Pydantic validation, size limits, text
   output-encoded, and no content ever reaches an LLM prompt as instructions.
5. Each product records source, external ID, last sync time, and image
   source, licence and attribution (FR-IMP-006, 007).
6. Contract tests use recorded fixtures; CI never calls the live source.

## Alternatives Considered

| Alternative | Reason not chosen |
|---|---|
| Choose a live free API now | No candidate has been reviewed against its terms; registration and keys need the owner; blocks M5 on external action |
| Scrape retailer or manufacturer sites | Violates site terms and NFR-COST-007; legal and ethical risk; brittle |
| Paid data subscription | Out of scope (NFR-COST-007) |
| Files and simulator only, no adapter code | Leaves the adapter, quota and resilience requirements (FR-IMP-018 to 020) untested; the fixture server keeps them verifiable |

## Consequences

**Positive**

- Zero cost, zero external dependency and no terms risk during M5; tests and
  demos are deterministic and offline.
- The adapter contract is proven against fixtures, so adding an approved
  source later is configuration plus one adapter.

**Negative**

- No real market prices or live catalog in the demo; simulated prices must
  stay clearly labeled.
- Real-source behaviour (rate limits, schema drift) is untested until a
  source is approved.

## Related Requirements and Tasks

- Requirements: FR-IMP-001, FR-IMP-002, FR-IMP-006, FR-IMP-007, FR-IMP-013,
  FR-IMP-018, FR-IMP-019, FR-PLAT-002, FR-PLAT-004, NFR-COST-007, NFR-SEC-017
- Tasks: SHOP-053, SHOP-055, SHOP-058, SHOP-059, SHOP-060
- Documents: `docs/ARCHITECTURE.md` section 4, `docs/SECURITY.md` section 10

## Reconsideration Conditions

Revisit when the owner names a candidate source (record its terms in the
adapter page and extend this ADR or add a new one), or when a source's
terms change in a way that affects stored data.

---

**Process:** never edit the decision of an accepted ADR; supersede it with a
new ADR instead.
