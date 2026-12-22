# ADR-0029: Real-World Catalog Profile

| Field | Value |
|---|---|
| Status | Proposed |
| Date | 2026-12-22 |
| Deciders | Project owner |
| Jira | SHOP-128 |

## Context

The owner asked on 2026-12-22 for a storefront of genuine electronics products: real brands,
models and manufacturer identifiers, verified specifications, real photographs with documented
reuse permission, and original descriptions, targeting at least 500 active products across the
eight departments. The synthetic dataset (FR-IMP-021, FR-IMP-023, AC-005, AC-027) must stay
unchanged for CI, deterministic tests and performance benchmarks (FR-IMP-024).

Constraints:

- ADR-0017 allows only local files, the demo dataset and the price simulator until the owner
  approves, in writing, a named free source whose terms permit the use. Owner-curated files are
  already permitted (NFR-COST-007). No scraping, no paid source.
- ADR-0018 forbids hotlinking remote images from the storefront, requires remote images to be
  fetched by the worker from allow-listed hosts, re-encoded and stored locally, and rejects
  images without a recorded permitted licence.
- Third-party catalog data and images must not enter the public repository or public container
  images unless redistribution is explicitly permitted (owner instruction).
- PRD section 18 allows manufacturer trademarks for factual product naming only, with no claim
  of affiliation. CLAUDE.md section 3 ("synthetic demo data only") and FR-REV-001 (synthetic
  reviews) were written for the synthetic catalog; see Consequences.
- The source evaluation is in `docs/integrations/realworld-sources.md`.

## Decision

Add a **`realworld` catalog profile**: a separate local database and media root, filled through
the existing M5 import pipeline from verified records, with real product identity and
specifications kept apart from simulated commerce data. The **`demo` profile stays the default**
and is not changed.

1. **Isolation.** The profile is selected by `CATALOG_PROFILE=realworld` (typed setting, default
   `demo`) and runs against a database whose name ends in `_realworld` and a media root under
   `.local-data/realworld/` (already git-ignored, outside every Docker build context).
   `python -m app.seed demo` refuses a `_realworld` database; a new `python -m app.seed
   realworld` seeds the shared taxonomy only and refuses any database that holds `demo` or
   `perf` products. CI, tests and benchmarks never select the profile.
2. **Taxonomy.** The eight departments and attribute schemas of `demo/categories.json` are
   reused. Attributes are added only where verified data needs them, in a reviewed change, and
   never made `required` when sources cannot fill them.
3. **Sources (ADR-0017 still governs).** Records come from source adapters behind the existing
   `product_data` port:
   - `realworld_curated` (permitted today): an owner-curated manifest built from official
     manufacturer specification pages, with a source URL and a verbatim evidence quote for each
     specification value. Kept in `.local-data/realworld/`, never committed.
   - `wikidata` (CC0) and `energy_star` (US EPA, public domain) for identity, specifications
     and UPCs, and `wikimedia_commons` for image metadata: implemented only after the owner
     approves each source in writing and its `docs/integrations/<source>.md` page is complete.
     Each is disabled by default, has a Gatekeeper-enforced quota and uses recorded fixtures in CI.
     Adapter output is a candidate record that a person confirms against the manufacturer
     page before import.
   - **Open Icecat is not used.** Its licence (§10) and Fair Use Policy forbid AI use without a
     commercial licence, which rules out the shopping assistant. It is reconsidered only if
     Icecat confirms the use in writing.
4. **Pipeline reuse.** Records are converted to the documented import format (`spec.*`
   columns) and go through the unchanged `import_products` job: row validation, GTIN check
   digits, exact duplicates (GTIN, brand + MPN), fuzzy-title hold for review, idempotent upsert
   keyed by `(source, external_id)`. A product is imported as **draft** and activated only when
   its image is stored locally and its category's required attributes are present.
5. **Images.** Every product image goes through the existing worker-only `ingest_image` job
   (exact-host allow-list, SSRF guard, magic bytes, Pillow re-encode, metadata stripped) into the
   profile's media root; the storefront serves `/api/v1/media/...` and never hotlinks. Licence,
   author attribution, source page URL and fetch time are recorded per image and shown on the
   product page. A product with no image of its exact model stays draft: no substitutes,
   no sibling-model photos, no generated images.
6. **Provenance.** A product records its identity source (`source`, `external_id`, source page
   URL, retrieval date). Specification evidence stays in the local manifest. Missing values stay
   missing: no invented specifications, GTINs, images or variants; the comparison table shows
   "Not stated" for them.
7. **Simulated commerce, labelled.** Prices (integer USD cents) come from the seeded price
   simulator within category price bands, stock from the seeded inventory generator; both are
   labelled "Simulated" on product cards, product pages, comparison and assistant answers. The
   profile shows **no reviews and no ratings** (no fabricated opinions about real products).
   Payments stay simulated.
8. **Storefront, search and assistant.** No profile-specific code paths beyond labels: search,
   facets, comparison and the assistant's MCP catalog tools read the same tables. The
   attribution panel names the real data source instead of the synthetic-data notice. The
   assistant's grounding rules (ADR-0022) apply unchanged; a separate local evaluation set
   checks that its recommendations cite imported products only.

### Open decisions for the owner

1. **Activation without an image.** Under the strict rule (rule 5), only about one pilot product
   in three can be active. Options:
   - (a) keep the rule and accept fewer than 500 active products until more images are found;
   - (b) allow `realworld` products to be active with the existing "No image available"
     placeholder. This changes the M5 rule "an active product needs an image" for this profile
     only.
2. **Ratings.** The recommendation is none (rule 7). The alternative is a simulated aggregate
   rating, labelled, with no review text.
3. **Source approvals.** Wikidata, ENERGY STAR and Wikimedia Commons, each approved in writing
   (ADR-0017), plus the contact to put in the Wikimedia User-Agent.
4. **Document amendments on acceptance.** CLAUDE.md section 3, FR-REV-001, and the storefront
   attribution text, which today says products "do not describe real products".

## Alternatives Considered

| Alternative | Reason not chosen |
|---|---|
| Replace the synthetic dataset with real products | Breaks deterministic CI, AC-005/AC-027 and the performance dataset; real data cannot be committed |
| Mix real and synthetic products in one database | Fictional and real brands side by side mislead shoppers and the assistant; the synthetic notice could not be shown per product reliably |
| Commit the real catalog to the repository | Source terms do not grant redistribution (Open Icecat, manufacturer pages); share-alike images impose obligations on the whole bundle |
| Hotlink manufacturer or Commons images | Rejected by ADR-0018 (privacy, CSP, breakage, no licence control) |
| Scrape retailer or manufacturer sites | Forbidden by ADR-0017 and PRD section 18 |
| Simulated reviews on real products | Fabricated opinions about real, named products could mislead or disparage; ratings are not needed to demonstrate the storefront |
| Paid catalog feeds (Full Icecat, GS1 data) | Out of scope (NFR-COST-007) |
| Open Icecat as the main source | §10 and the Fair Use Policy forbid AI use; image rights not cleared; sponsor coverage of the requested brands unproven |
| Automated harvesting of manufacturer spec pages | Forbidden by their terms (Apple, Intel, Samsung) and several sites block automated access; manual reading only |

## Consequences

**Positive**

- The storefront, search, comparison and assistant can be demonstrated on genuine products
  with traceable sources, without changing the synthetic baseline.
- Almost all ingestion, validation, duplicate detection, image safety and job machinery is
  reused; new code is a profile setting, a seed command, a manifest converter, labels and, after
  approval, one adapter per source.

**Negative**

- The real catalog is not reproducible from a fresh clone: a contributor needs the local
  manifest or approved source access. CI proves the code paths with synthetic fixtures only.
- Image coverage limits the active catalog: products without an exact-model image with a
  permitted licence stay draft. Reaching 500 active products depends on an approved image source.
- Specifications go stale; refreshes are manual (curated) or scheduled (approved adapters).
- Documentation conflict to resolve on acceptance: CLAUDE.md section 3 and FR-REV-001 need an
  amendment scoping "synthetic data only" and synthetic reviews to the `demo` profile.

## Related Requirements and Tasks

- Requirements: FR-IMP-001 to 009, FR-IMP-013, FR-IMP-018 to 022, FR-CAT-003, FR-CAT-004,
  FR-REV-001, NFR-COST-007, NFR-SEC-011, NFR-SEC-017
- Tasks: SHOP-128 (this decision); SHOP-055, SHOP-058, SHOP-059, SHOP-061, SHOP-062 (reused)
- Documents: `docs/integrations/realworld-sources.md`, ADR-0017, ADR-0018, ADR-0022

## Reconsideration Conditions

Revisit when a source's terms change, when the owner approves or withdraws a source, when the
active catalog cannot reach 300 products with approved image sources, or when a real catalog
must be shared beyond the owner's machine (that needs a redistribution grant).

---

**Process:** never edit the decision of an accepted ADR; supersede it with a new ADR instead.
