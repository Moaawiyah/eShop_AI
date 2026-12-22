# Real-World Catalog: Source Evaluation (SHOP-128)

| Field | Value |
|---|---|
| Task | SHOP-128 |
| Status | Evaluation accepted; four sources approved by the owner on 2026-12-22 (see Approvals). Adapters implemented in Phase 2, **disabled by default** |
| ADR | [ADR-0029](../adr/0029-realworld-catalog-profile.md) (*Accepted*), [ADR-0017](../adr/0017-product-data-sources.md), [ADR-0018](../adr/0018-product-image-storage.md) |
| Reviewed | 2026-12-22, from official terms and documentation pages; no account was registered and no credentialed API call was made |

This page compares the free candidate sources for a catalog of genuine electronics products. It
is the evaluation that comes before the per-source pages ADR-0017 rule 1 requires. Each approved
source still needs its own `docs/integrations/<source>.md` page before its adapter is enabled.
Quotations are short excerpts. Terms change, so re-read them before enabling an adapter.

## Approvals

Project owner, 2026-12-22 (written approval required by ADR-0017):

| Source | Approved scope |
|---|---|
| Manufacturer documentation | Manually verified factual specifications |
| Wikidata | Structured data through official interfaces |
| ENERGY STAR | Official product datasets, subject to their reuse terms |
| Wikimedia Commons | Official API; User-Agent `eShop_AI/0.1 (https://github.com/Moaawiyah/eShop_AI)` |

Open Icecat stays disabled. No other source is approved: no unauthorized scraping, no paid API and
no bypassing of access restrictions.

## Summary

| Source | Use | Terms (short) | Storage and redistribution | Quota | Assistant | Recommendation |
|---|---|---|---|---|---|---|
| Official manufacturer pages | Identity, specifications (manual) | Site terms forbid copying text and photos and automated harvesting (Apple, Intel, Samsung) | Facts only, with a source URL; never text, photos or logos | Manual reading only | Facts usable | **Use**: manual verification and evidence (approved) |
| Wikidata | Identity, CPU/GPU specifications, Commons image links | CC0 | Free, no attribution required | Query service: 60 s processing per 60 s, 5 parallel queries; identifying User-Agent | Usable | **Use** (approved) |
| ENERGY STAR (US EPA) | Monitors, TVs, computers; genuine UPCs | US EPA data: public domain by default | Free | SODA: shared pool without an app token (no stated number) | Usable | **Use** for displays and computers (approved) |
| Wikimedia Commons | Product photographs | Per file: CC0, PD, CC BY, CC BY-SA | Store, re-encode and redistribute under each file's licence, with author, licence and link | API: 200/min with an identifying User-Agent (10/min without contact details); downloads: concurrency ≤ 2, standard thumbnail sizes | Not applicable | **Use**: the only free image source (approved) |
| Open Icecat | Identity, specifications, GTINs, images | Open Content License v1.4: free account; §10 forbids "automated synthetic content creation" | Exact copies only, share-alike; images **not** cleared by Icecat | 100 requests/s per IP; fair use 1 million data sheets/month | **Not permitted** without a commercial licence (Fair Use Policy) | **Do not use** unless Icecat confirms in writing |
| EPREL (EU) | Displays, TVs, smartphones | Custom API terms; data must be kept current when stored locally | Local only | API key through a signed declaration | Not stated | Later, local only, if a key is granted |
| Open Products Facts | GTIN cross-check | ODbL data, CC BY-SA images | Share-alike | 15 reads/min | Usable | Not useful: about 675 electronics products, no specifications |
| UPCitemdb, Verified by GS1, Kaggle datasets | GTINs, bulk data | Customer-only licence; 30 lookups a day; scraped retailer data | No redistribution right or provenance | — | — | **Reject** |

## Details

### Official manufacturer specification pages

- Apple's site terms forbid copying site content without consent, and its guidelines require
  written permission for any Apple photograph and prohibit use of the Apple logo
  (`apple.com/legal/internet-services/terms/site.html`,
  `apple.com/legal/intellectual-property/guidelinesfor3rdparties.html`).
- Intel's terms forbid automated searches, data mining and systematic downloads
  (`intel.com/content/www/us/en/legal/terms-of-use.html`, sections 4.1.14 to 4.1.17).
- Samsung's terms forbid collecting or harvesting data from its sites (`samsung.com/us/common/legal/`).
- **Rule:** a person reads the page and records facts (values) with the URL and a short quote as
  evidence. No automated crawling, no copied descriptions, no photos or logos. Several sites
  (sony.com, jbl.com, dell.com support, msi.com, lg.com/us) refuse automated requests; access
  controls are respected, never bypassed. Official PDFs (datasheets, help guides, QuickSpecs)
  are the fallback.

### Wikidata

- Structured data is CC0 (`wikidata.org/wiki/Wikidata:Licensing`).
- Useful properties: P176 manufacturer, P1716 brand, P13351 model number, P13802 part number,
  P3962 GTIN, P18 image, P1141 cores, P2149 clock frequency, P2229 thermal design power,
  P13525 RAM capacity.
- Coverage is uneven. CPUs and GPUs carry specifications (the Ryzen 7 7800X3D item has cores,
  clocks, TDP, socket, part numbers and a GTIN). Headphones, mice and monitors are often bare
  (the WH-1000XM5 item has manufacturer and inception only). GTIN appears on about 2,900 items
  in all of Wikidata, about 45 of them for the requested brands.
- The query service v1 remains available through June 2027 and may degrade from February 2027;
  the adapter must target the successor endpoint.

### ENERGY STAR (data.energystar.gov)

- Dataset licence: EPA data is "by default in the public domain" (`edg.epa.gov/EPA_Data_License.html`).
  The ENERGY STAR mark is a registered trademark: the logo is not shown.
- Datasets: Certified Displays (about 3,000 rows), Televisions (165), Computers (about 1,850),
  with brand, model name, model number, UPC, screen size, resolution, panel type, CPU, RAM.
- UPC coverage is partial (for example Dell displays 129 of 140, Samsung displays 11 of 154).
  Model numbers are certification variants and need normalising to the retail model.

### Wikimedia Commons

- Each file has its own licence. Reuse needs the author, the licence and a link
  (`commons.wikimedia.org/wiki/Commons:Reusing_content_outside_Wikimedia`). Share-alike files keep
  their licence. The permitted list is CC0, public domain, CC BY and CC BY-SA (2.0 to 4.0);
  GFDL-only and non-free files are rejected.
- Photos of utilitarian electronics are generally acceptable (`Commons:Derivative_works`), but
  screens showing wallpaper or UI, boxes and printed packaging carry their own copyright
  (`Commons:Packaging`): such files are rejected.
- The API exposes `LicenseShortName`, `Artist`, `Credit` and `UsageTerms` through
  `prop=imageinfo&iiprop=extmetadata`. `Artist` is HTML and is stripped to text before storage.
- Wikimedia requires an identifying User-Agent with contact details
  (`foundation.wikimedia.org/wiki/Policy:User-Agent_policy`). The project's generic
  `INTEGRATION_USER_AGENT` gets the 10 requests/minute tier, so requests to Wikimedia send the
  approved User-Agent above.
- Image downloads: at most 2 concurrent requests, standard thumbnail widths only (for example
  960 or 1280 px). Thumbnails are served from `thumb.wikimedia.org` and originals from
  `upload.wikimedia.org`: both go on `IMAGE_INGEST_ALLOWED_HOSTS`.
- Image-to-model matching cannot be automated reliably: file titles are free text and sibling
  models look alike. Every image is reviewed at full resolution before it is used.
- Files copied from another site, such as stills from YouTube videos, carry a licence claim that
  Commons volunteers check. Only files whose Commons licence review is complete are accepted.

### Open Icecat

- Free, but needs a registered account that accepts the Open Content License
  (`iceclog.com/open-content-license/`, v1.4, 11 February 2026).
- §10 makes copying and redistribution conditional on the data not being used for
  "automated synthetic content creation", and the Fair Use Policy
  (`iceclog.com/open-icecat-fair-use-policy/`) prohibits AI use without a commercial licence.
  The shopping assistant generates answers from catalog data, so Open Icecat data cannot be
  used for it.
- Brand coverage is limited to brands that sponsor Icecat. The current sponsor list
  (`icecat.biz/menu/partners`) and the binding user terms could not be read (bot challenge).
  Older evidence names HP, Sony, Intel and Samsung; there is none for the other twelve
  requested brands.
- Image rights are expressly not covered by the Icecat licence ("Download and use thereof are at
  Client's own risk"). Required attribution: "Specs Icecat" with a link, a database-right notice
  and an "AS IS" disclaimer on every product page.

### Rejected sources

- **UPCitemdb:** the free plan is 100 requests a day under a customer-only licence with no
  redistribution right.
- **Verified by GS1:** 30 single lookups a day. Manual spot checks are acceptable, bulk import is not.
- **Kaggle electronics datasets:** scraped retailer listings, which breaks the no-scraping rule.
- **Retailer sites and APIs:** excluded by ADR-0017 and PRD section 18.

## Storage and redistribution rules for the profile

| Material | Public repository and images | Local `.local-data/realworld/` |
|---|---|---|
| Curated facts with manufacturer evidence | No (mixed provenance; EU database right) | Yes |
| Wikidata, ENERGY STAR extracts | Permitted (CC0, public domain), kept local anyway for one rule | Yes |
| Commons images | Permitted per file licence, kept local anyway (share-alike notices) | Yes, re-encoded |
| Open Icecat data and images | No | Not used |
| Original descriptions written for the project | Yes | Yes |

CI and the public container images contain synthetic data only.

## Pilot results (2026-12-22)

The pilot covers 21 candidate products across all eight departments.

- **19 verified:** each specification value has an official URL and a verbatim quote.
- **2 excluded:** Lenovo Tab P12 (configuration, RAM and storage not verifiable) and Acer Swift
  Go 14 (no official page reachable).
- **2 GTINs from official documents:** MSI MAG 271QPX QD-OLED (EAN in MSI's spec sheet) and
  Galaxy S24 SM-S921UZKAXAA (UPC in Samsung US price files). The other 17 have none and are left
  empty.
- **Unpublished values left out:** iPhone RAM and battery capacity, the WH-1000XM5 and QC Ultra
  fit, PS5 maximum resolution, DualSense battery life, U2723QE and E24 G5 adaptive sync.
- **5 of 19 have an exact-model photograph** with a permitted licence: MX Master 3S, DualSense,
  RTX 4090 Founders Edition, Ryzen 7 7800X3D and iPhone 15.
- **Validation:** all 19 records pass the unchanged M5 row validator (`RowValidator`) against
  the committed taxonomy. The 5 with a photograph validate as `active`. The other 14 validate as
  `draft`, because the profile policy that allows `active` without a photograph came with Phase 2.
  Five deliberately broken copies were rejected: bad GTIN check digit, host not allow-listed,
  wrong attribute type, unknown attribute, image without licence. No database import has run yet.

### Image recheck

The owner asked for the uncertain images to be rechecked. The accepted files were reviewed
against their Commons pages, and the doubtful ones at full resolution.

| Product | Result | Evidence |
|---|---|---|
| iPhone 15 | Accepted | The photographer's About screen photo of the pink handset, taken 6 seconds earlier at the same place, shows "iPhone 15" and 128 GB. CC BY-SA 4.0, own work |
| RTX 4090 Founders Edition | Replaced | The first choice (a ZMASLO video still) has an open licence review. The new file, `Leistungsanalyse NVIDIA GeForce RTX 4090 (Geekerwan) 02 cropped.jpg`, shows the whole card; CC BY 3.0, licence review completed 2026-06-07 |
| Core i9-14900K | **Rejected** | The file is mislabelled: the chip reads "i5-14600K, SRN43". Its licence review is also open. The product uses the placeholder |
| Ryzen 7 7800X3D | Accepted | The chip shows the model name and OPN 100-000000910. CC0, licence review passed |
| MX Master 3S | Accepted | Logi Bolt receiver visible; the photographer identifies and categorizes the exact model. CC BY 4.0, own work |
| DualSense | Accepted | Original white controller. CC BY-SA 4.0, own work |
| Galaxy S24 | Rejected | The lock screen shows Samsung artwork, and the S24 and S24+ look alike from the front |

Photographs of sibling models (WH-1000XM3, Flip 5, original MX Keys, 990 PRO 4 TB) were not
accepted. A possible i9-14900K source is `Intel Core 14 Generation First Review – i7 Slightly
Upgraded (极客湾Geekerwan) 02.png` (CC BY 3.0, licence review completed). It shows several
processors side by side and would need cropping, which the ingestion job does not do.

**Lesson for the expansion:** a file title is not evidence. The mislabelled i9-14900K photograph
passed a first review at thumbnail size and was caught only at full resolution.

## Phase 2 results (2026-12-22)

Counted in the running `realworld` database after import, not in the manifest. **602 distinct models from 47 brands**
are active; **103 (17%) have a verified photograph**, the other 499 show the labelled placeholder.

| Batch (source of the record) | Products | With photograph |
|---|---|---|
| Manufacturer documentation (includes the 19 pilot products) | 199 | 41 |
| Wikidata | 168 | 62 |
| ENERGY STAR | 235 | 0 |

| Department | Products | With photograph |
|---|---|---|
| Laptops & Computers | 122 | 0 |
| Smartphones & Tablets | 132 | 63 |
| TVs & Monitors | 128 | 0 |
| Gaming Consoles & Accessories | 35 | 17 |
| Computer Components | 85 | 19 |
| Storage & Networking | 39 | 1 |
| Audio | 34 | 2 |
| Electronics Accessories | 27 | 1 |

- **Facts:** 2,085 specification values, all with a source URL; 124 GTINs from the sources. The audit command reports
  no problem and a second import changes nothing.
- **Photograph licences:** CC BY-SA 71, CC BY 22, CC0 6, public domain 4.

### Known limits

- **Thin records.** 357 of 602 products have only two or three specifications, because the approved sources publish no
  more. 151 descriptions repeat another product's wording: they are built from the recorded facts, and similar monitors
  or computers have the same facts. Nothing was added from general knowledge to hide this.
- **Uneven photographs.** Commons has few exact-model photographs of laptops, televisions and monitors, so those
  departments have none.
- **Photograph review.** An AI reviewer checked 98 of the 103 photographs, not a person. Some models look like
  their siblings, and there the match rests on the uploader's label and category. The owner can check the contact
  sheets in `.local-data/realworld/photo-review/`, where these are marked.
- **ENERGY STAR quality.** Manufacturers report the data. One monitor's panel type contradicted its other values and
  was left out. Sizes of one monitor or television series are separate records because each has its own model number.
- **Assistant.** The name rules were measured on all 602 names in nine phrasings: 98.0% put the named product first, 1.0%
  list it among its siblings, 1.0% find no name (for example "the 13" for the OnePlus 13, or "iPad" alone) and
  none answered with a wrong product. Of 156 real or invented models
  that are not in the catalog, a few still get a close relative ("Pixel Fold" gets the Pixel 9 Pro Fold).
- **Assistant requests.** Text rules read prices, brands and the known requirements. Wishes such as "lightest" or
  "biggest screen" are not ranked: the reply lists what was applied and says that the rest was not checked. A value no
  source states cannot match, so "a MacBook with 16 GB RAM" finds nothing although such MacBooks exist. The assistant
  runs on the mock provider, which picks the product type by keyword: a sentence that names two types ("I don't have
  an Apple phone, recommend a laptop") can get the wrong one.
- **Prices** are simulated from the category and a tier. They do not follow market prices, and close models can be
  priced in an unexpected order.
