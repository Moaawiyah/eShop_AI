# ADR-0029: Real-World Catalog Profile

| Field | Value |
|---|---|
| Status | Accepted |
| Date | 2026-12-22 |
| Deciders | Project owner (accepted with amendments, 2026-12-22) |
| Jira | SHOP-128 |

## Context

The owner asked on 2026-12-22 for a storefront of genuine electronics products: real brands,
models and manufacturer identifiers, verified specifications, photographs with documented reuse
permission, and original descriptions, with at least 500 products across the eight departments.
The synthetic dataset (FR-IMP-021, FR-IMP-023, AC-005, AC-027) must stay unchanged for CI,
deterministic tests and performance benchmarks (FR-IMP-024).

Constraints:

- ADR-0017 allows only local files, the demo dataset and the price simulator until the owner
  approves, in writing, a named free source whose terms permit the use. No scraping, no paid
  source.
- ADR-0018 rejects hotlinking from the storefront. The worker fetches remote images from
  allow-listed hosts, re-encodes and stores them, and rejects images without a recorded
  permitted licence.
- Third-party catalog data and images must not enter the public repository or public container
  images unless redistribution is explicitly permitted (owner instruction).
- PRD section 18 allows manufacturer trademarks for factual product naming only, with no claim
  of affiliation.
- Free photographs of exact models are scarce: 5 of the 19 pilot products have one
  (`docs/integrations/realworld-sources.md`).

## Decision

Maintain **two completely isolated catalog profiles**, selected by the typed setting
`CATALOG_PROFILE`. `synthetic` is the default and keeps the existing deterministic data for CI,
tests, benchmarks and development. `realworld` holds verified commercial products for the
portfolio showcase, imported through the existing M5 pipeline. Commerce stays simulated in both.

1. **Isolation.** `realworld` has its own PostgreSQL database (name ending in `_realworld`), its
   own Redis logical database and its own media root under `.local-data/realworld/` (already
   git-ignored and outside every Docker build context). Accounts, carts, orders, jobs, caches and
   images are never shared. The application, the worker and the seed commands refuse to start
   when the profile and the database do not match. `python -m app.seed demo` refuses a
   `_realworld` database. CI, tests and benchmarks never select `realworld`.
2. **Taxonomy.** Both profiles use the eight departments and attribute schemas of
   `demo/categories.json`. Attributes are added only where verified data needs them, in a reviewed
   change, and never made `required` when sources cannot fill them.
3. **Sources.** ADR-0017 still governs. The owner approved four sources on 2026-12-22:
   - manually verified factual specifications from manufacturer documentation;
   - Wikidata structured data through its official interfaces;
   - ENERGY STAR official product datasets, subject to their reuse terms;
   - Wikimedia Commons through its official API.

   Each adapter stays disabled by default, needs its `docs/integrations/<source>.md` page before it
   is enabled, has a Gatekeeper-enforced quota and uses recorded fixtures in CI. Requests to
   Wikimedia send the User-Agent `eShop_AI/0.1 (https://github.com/Moaawiyah/eShop_AI)`.
   **Open Icecat stays disabled**: its terms do not clearly permit use by an AI assistant. No other
   provider is approved.
4. **Facts.** Every specification value is checked against an actual source and recorded with its
   URL and an evidence quote. Model knowledge alone is never evidence. Unpublished values stay
   missing and show as "Not stated". Specifications, GTINs and configurations are never invented.
5. **Counting.** The target is at least 500 **distinct** products. Colours, capacities, regional
   codes and bundles of one model are one product, never separate ones. Recognizable brands and
   recent products come first; popular older models are allowed.
6. **Pipeline reuse.** Records use the documented import format (`spec.*` columns) and the
   existing `import_products` job: row validation, GTIN check digits, exact duplicates (GTIN,
   brand + MPN), fuzzy-title hold and idempotent upsert keyed by `(source, external_id)`.
7. **Images.**
   - A verified `realworld` product may be active **without a photograph**. It then shows a neutral
     placeholder clearly labelled as such. The M5 rule that an active product needs an image stays
     in force for `synthetic`.
   - Products with genuine photographs are preferred on the home page, in the hero, featured
     collections and promotional sections. Coverage grows progressively and never blocks the
     catalog.
   - Photographs go through the worker-only `ingest_image` job (host allow-list, SSRF guard, magic
     bytes, re-encode, metadata stripped). The storefront serves the stored copy and never
     hotlinks. Licence, author, source page URL and fetch time are stored and the attribution is
     shown on the product page.
   - Photographs of sibling models, AI-generated replicas and unlicensed retailer images are never
     used. A person confirms the model at full resolution from visible markings or corroborating
     evidence; a file title is not enough. A file taken from a third-party site (for example a
     YouTube still) also needs a completed Commons licence review.
8. **Reviews and ratings are disabled** in `realworld`: none are stored, shown, submitted, used as
   filters or sort orders, or used by the assistant. No customer opinion about a real product is
   fabricated.
9. **Simulated commerce, labelled.** USD prices (integer cents), inventory, payment processing and
   order fulfilment stay simulated and are clearly labelled wherever they appear, including
   comparison and assistant answers.
10. **Storefront, search and assistant.** Both profiles use the same code, API contracts and
    security controls. The attribution panel names the real source instead of the synthetic-data
    notice. The assistant's grounding rules (ADR-0022) apply unchanged; a local evaluation set
    checks that answers name imported products only.

Third-party data and images stay in local storage. Everything `realworld` needs in CI is proven
with synthetic fixtures.

## Alternatives Considered

| Alternative | Reason not chosen |
|---|---|
| Replace the synthetic dataset with real products | Breaks deterministic CI, AC-005, AC-027 and the performance dataset |
| Mix real and synthetic products in one database | Fictional and real brands side by side mislead shoppers and the assistant |
| Commit the real catalog to the repository | Mixed provenance; manufacturer terms grant no redistribution; share-alike images bring their own obligations |
| Keep products without a photograph as drafts | At the pilot's rate, 500 active products would need about 1,900 verified records |
| Hotlink manufacturer or Commons images | Rejected by ADR-0018 (privacy, CSP, breakage, no licence control) |
| Scrape or harvest retailer or manufacturer sites | Forbidden by ADR-0017, PRD section 18 and the sites' terms (Apple, Intel, Samsung) |
| Simulated ratings or reviews on real products | Fabricated opinions about real, named products could mislead or disparage |
| Open Icecat as the main source | AI use not clearly permitted; image rights not cleared; coverage of the requested brands unproven |
| Paid catalog feeds (Full Icecat, GS1 data) | Out of scope (NFR-COST-007) |

## Consequences

**Positive**

- The storefront, search, comparison and assistant can be shown on genuine products with
  traceable sources, without changing the synthetic baseline.
- Ingestion, validation, duplicate detection, image safety and jobs are reused. New code is a
  profile setting with its guards, a seed command, a manifest converter, labels, the two profile
  policies (images, ratings) and one adapter per approved source.

**Negative**

- The real catalog cannot be reproduced from a fresh clone: it needs the local manifest. CI
  proves the code paths with synthetic fixtures only.
- Most products will show a placeholder at first. The pilot found an exact-model photograph for
  about one product in four.
- Manual verification is the slowest step of reaching 500 products, and specifications go stale.
- Two profiles mean two behaviours to test for images and ratings.

## Related Requirements and Tasks

- Requirements: FR-IMP-001 to 009, FR-IMP-013, FR-IMP-018 to 030, FR-CAT-003 to 005,
  FR-SRCH-004, FR-SRCH-006, FR-PDP-001, FR-PDP-003, FR-REV-001 to 004, NFR-COST-007,
  NFR-SEC-011, NFR-SEC-017
- Tasks: SHOP-128; SHOP-055, SHOP-058, SHOP-059, SHOP-061, SHOP-062 (reused)
- Documents: `docs/integrations/realworld-sources.md`; ADR-0017, ADR-0018 and ADR-0022, which stay
  in force

## Reconsideration Conditions

Revisit when an approved source changes its terms or is withdrawn, when Icecat confirms the
assistant use in writing, when 500 distinct products cannot be verified from the approved
sources, or when the real catalog must be shared beyond the owner's machine (that needs a
redistribution review).

---

**Process:** never edit the decision of an accepted ADR; supersede it with a new ADR instead.
