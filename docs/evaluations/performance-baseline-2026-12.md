# Performance Baseline on PE-1 (SHOP-081)

**Status: FINAL for the MVP baseline, with two stated limits** (the machine was shared, and the
product-page fix lives in PR #140). Every measured item meets its threshold: AC-026, AC-030 and AC-031
are PASS on the images below. Method: ADR-0024 (accepted), `tests/performance/README.md`. Raw summaries:
`docs/evaluations/raw/final/`. The earlier provisional runs (old images, loaded machine) are kept in
`docs/evaluations/raw/` and `raw/under-load/` for history only; they are superseded by this document.

## Provenance

| Item | Value |
|---|---|
| Measured code | `main` at `baad599` plus PRs #136 and #140 (commit `a486928`, branch `perf/SHOP-081-lcp`); **the LCP fixes of #140 are required for the Lighthouse results below** |
| Images | `eshop-ai-backend:m7f` `sha256:adab6e6d99a3`, worker `sha256:9ab9b52cdd73`, `eshop-ai-frontend:m7f` `sha256:d6b22e61fb25`, `postgres:18.7-trixie`, `redis:8.12.1-trixie` (hardened images of #127, nonce CSP of #133) |
| Hardware | Apple M3, 8 logical CPUs, 16 GB RAM; Docker VM 8 CPUs, 7.75 GiB; Docker 29.9.3; macOS (Darwin 27.2.0) |
| Stack and limits | Compose project `m7f`, `compose.yaml` + the SHOP-076 PE-1 overlay `deployment/compose/compose.perf.yaml` (backend 2 vCPU / 2 GB, worker 1 / 1 GB, PostgreSQL 2 / 2 GB, Redis 0.5 / 512 MB, frontend 1 / 1 GB; confirmed by `docker inspect`, `final/environment.json`) + `tests/performance/compose.perf.yaml` (raised per-IP rate limits, mock assistant, `APP_ENV=development`) |
| Dataset | `perf-v1`, seed 20261201, database `eshop_perf`: 10,000 products, 500 customers (plus one administrator), 5,000 orders / 12,493 lines before the run (imports then add 30,000 products at the end, as designed) |
| Tools | k6 v2.4.0 `grafana/k6@sha256:3d8e5c7f1d53ec59408c2ffbd9943602a0985ffcbd4a2430ec00f3ffca89796e`; Lighthouse 13.9.0 (mobile, simulated slow 4G, 4x CPU); Chrome 158.0.8127.108; web-vitals 6.2.3; Node 26.0.0 |
| Background load | Not an idle machine. The owner's pre-existing stacks (`eshop_ai`, `eshop_e2e` with a Redis restart loop, `eshop_m3`) stayed up. 1-minute load at the start of each run: 2.2 / 2.4 / 2.3 (API runs), 1.8 to 2.5 (assistant), 2.6 to 3.3 (concurrency and browser tests). During the API runs other containers used a mean of 10 / 10 / 15 % of one core and other host processes 33 / 31 / 19 % of one core. Gate: load at most 3.0 and other containers at most 100 % of one core. Per-run files: `final/background-*` |

## AC-030: API load (three consecutive runs, steady state only)

20 constant signed-in VUs, seeded weighted journey, think time 1 to 3 s, 2 min warm-up, 1 min ramp-up, 10 min
steady state, 30 s ramp-down; about 6,050 requests per run, every response 2xx.

| Measure | Requirement | Run 1 | Run 2 | Run 3 | Median | Threshold | Result |
|---|---|---|---|---|---|---|---|
| Listing and search p95 | NFR-PERF-001 | 167.35 ms | 168.86 ms | 173.91 ms | **168.86 ms** | <= 300 ms | PASS |
| Product detail p95 | NFR-PERF-002 | 15.53 ms | 15.77 ms | 15.93 ms | **15.77 ms** | <= 200 ms | PASS |
| Cart and checkout p95 | NFR-PERF-003 | 21.50 ms | 22.52 ms | 22.82 ms | **22.52 ms** | <= 500 ms | PASS |
| Server errors and timeouts | NFR-PERF-004 | 0 % | 0 % | 0 % | **0 %** | < 1 % | PASS |

Realized request mix (listing / search / detail / compare / cart / checkout, %): run 1 34.5 / 25.0 / 20.3 / 5.4 /
11.1 / 3.7; run 2 35.6 / 24.8 / 20.4 / 4.3 / 11.2 / 3.7; run 3 35.4 / 24.6 / 19.6 / 5.4 / 11.4 / 3.5. Checkout is
below its 5 % because a VU with an empty cart first adds an item (counted as cart); about 220 orders per run.

## NFR-PERF-007: AI assistant, mock provider (5 VUs, 5 minutes after a 2 minute warm-up)

| Run 1 | Run 2 | Run 3 | Median | Threshold | Result |
|---|---|---|---|---|---|
| 238.60 ms | 244.54 ms | 371.88 ms | **244.54 ms** | p95 <= 1,000 ms | PASS |

About 715 requests per run, no errors. The AI evaluation queries are written for the 530-product demo catalog,
so some answers are "no match" on the 10,000-product perf dataset; the cost model is the same.

## AC-026: import throughput (10,000 valid records, one worker)

| Run | Job rate (records/min) | End to end (records/min) | Status |
|---|---|---|---|
| 1 | 19,212 | 17,602 | succeeded, 10,000 created |
| 2 | 20,530 | 19,962 | succeeded, 10,000 created |
| 3 | 20,034 | 18,696 | succeeded, 10,000 created |

Median 18,696 per minute against >= 1,000: **PASS** (about 18 times the requirement), measured end to end
including the dry run, confirmation and queue latency, with the worker at 1 vCPU / 1 GB.

## Checkout concurrency (NFR-REL-001)

50 distinct accounts, each sending the same purchase twice at the same instant with one idempotency key, for a
product with 10 units, three runs. Verified in PostgreSQL after each run: stock exactly 0 and never negative,
10 paid orders and 10 paid units, stock ledger -10, one order per idempotency key, totals equal line sums,
payments equal totals, clients saw exactly the paid orders, replays returned the same order, the 40 losers got
409 `out_of_stock`, no 5xx. **PASS x3** (`final/checkout-verify-run*.json`).

## AC-031: Lighthouse mobile (median of three runs) and INP

| Page | Performance (>= 85) | Accessibility (>= 90) | LCP (<= 2.5 s) | CLS (<= 0.1) | TBT (context only) |
|---|---|---|---|---|---|
| Home | 100 (100/100/100) | 100 | **0.94 s** (0.94/0.94/0.92) | 0 | 28.5 ms |
| Listing | 99 (99/99/99) | 99 | **2.16 s** (2.18/2.16/2.15) | 0 | 17.5 ms |
| Product | 100 (100/100/100) | 100 | **0.93 s** (0.93/0.93/0.94) | 0 | 13 ms |

INP is not taken from Lighthouse and TBT is not used as a substitute. Method (ADR-0024): Playwright with Chrome
(Pixel 7 touch profile, 4x CPU slowdown, slow-4G network) performs scripted taps, key presses and typing while
`web-vitals` `onINP` records it; three runs per page, median reported.

| Page | Run 1 | Run 2 | Run 3 | Median (<= 200 ms) | Registered interactions per run | Result |
|---|---|---|---|---|---|---|
| Home | 104 ms | 72 ms | 80 ms | **80 ms** | 28 / 30 / 32 | PASS |
| Listing | 104 ms | 136 ms | 104 ms | **104 ms** | 35 / 33 / 28 | PASS |
| Product | 96 ms | 88 ms | 72 ms | **88 ms** | 37 / 33 / 29 | PASS |

Facet taps on the listing now work (the selector matched the hidden desktop panel). Two steps are skipped on the
product page by design: the wishlist toggle needs a signed-in customer and the gallery thumbnails need a product
with several images; no accessibility defect (the controls are absent, not untappable).

## Bottlenecks found and fixed

| Finding | Evidence | Fix |
|---|---|---|
| Home CLS 0.196, performance 84 | footer jumped when the streamed page replaced the short loading skeleton | viewport-high placeholder; CLS 0 (#136) |
| Synthetic product images were 404 pages | `perf/<id>.jpg` does not exist | perf loader uses the storefront placeholders (#136) |
| Listing LCP image lazy-loaded | Lighthouse: 400 ms resource load delay | first four cards eager (#136) |
| Home LCP 3.16 s, product LCP 3.09 to 3.24 s | observed LCP under 0.4 s; the page sat behind the root and route loading boundaries (the root layout reads the CSP nonce, so every page is dynamic) and a streamed boundary is revealed only after React's batching delay, amplified by Lighthouse's throttling model | remove the root, storefront-group and product fallbacks, render the hero synchronously, cache public catalog reads for at most 10 s (#140). Home 0.94 s, product 0.93 s |

## Limits

- Lab figures from one machine that was shared with the owner's stacks; thresholds are met with wide margins
  (API p95 values are at most 58 % of the limit, the assistant is at 24 %, imports 18x), which makes the verdict
  robust against the background load, but the numbers are not an idle-machine capacity figure.
- The Lighthouse figures depend on PR #140; on `main` without it, home and product LCP are about 3.1 s.
- Listing LCP (2.16 s) is under the limit by 0.34 s; the placeholder image is the LCP element.
- The PE-1 figures are indicative for one developer machine; SHOP-112 repeats the test at scale.

## Repeat for v0.2.1 (2026-12-19)

Commit `5f85a75`, same machine, container limits, dataset, seed, k6 image and gate (load at most 3.0, other containers
at most 100 % of one core) as above. Raw files: `raw/v0.2.1/`.

| Measure | Run 1 | Run 2 | Run 3 | Median | Baseline | Threshold | Result |
|---|---|---|---|---|---|---|---|
| Listing and search p95 | 165.20 ms | 165.16 ms | 165.26 ms | **165.20 ms** | 168.86 ms | <= 300 ms | PASS |
| Product detail p95 | 15.22 ms | 13.52 ms | 16.91 ms | **15.22 ms** | 15.77 ms | <= 200 ms | PASS |
| Cart and checkout p95 | 21.93 ms | 21.06 ms | 21.97 ms | **21.93 ms** | 22.52 ms | <= 500 ms | PASS |
| Server errors and timeouts | 0 % | 0 % | 0 % | **0 %** | 0 % | < 1 % | PASS |
| Import, end to end (records/min) | 25,040 | 24,308 | 22,442 | **24,308** | 18,696 | >= 1,000 | PASS |

- The 1-minute load before the API runs was 2.94, 2.51 and 2.67 (baseline 2.2 to 2.4). Run 1 waited until the gate
  opened.
- The assistant, checkout concurrency, Lighthouse and INP tests were not part of this repeat.
- **Keep the order: load runs first, imports last.** A load run after the imports, on the same code, gave 69 ms for
  listing and search. Such a run is not comparable with this table. The reason was not investigated.
