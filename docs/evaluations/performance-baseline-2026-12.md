# Performance Baseline on PE-1 (SHOP-081)

**Status: PROVISIONAL AND PARTIAL.** All numbers below are provisional: they were measured on images built before PR #127 (hardened images) and #133 (nonce CSP, all routes dynamic) merged, on a shared machine that was not idle, and with an interim limits file instead of the Compose perf profile. AC-030 (NFR-PERF-001 to 004) is measured and passes. AC-026, the checkout
concurrency check, Lighthouse and INP were measured while the shared machine was heavily loaded
(load average 25 to 35): a "pass" there is conservative, but they are not quiet-machine figures.
The assistant test (NFR-PERF-007) is NOT VERIFIED. Everything must be re-run on the final `main`
images and the Compose perf profile (PR #131); see "Open items". Method: ADR-0024 (proposed),
`tests/performance/README.md`. Raw summaries: `docs/evaluations/raw/` (quiet runs) and
`docs/evaluations/raw/under-load/`.

## Environment

| Item | Value |
|---|---|
| Hardware | Apple M3, 8 logical CPUs, 16 GB; Docker VM 8 CPUs, 7.75 GiB; Docker 29.9.3 |
| Stack | Compose project `m7f`, images `eshop-ai-backend:m7f` (`sha256:d9279e98e690`) and `eshop-ai-frontend:m7f` (`sha256:3f0565a53597`), built from this branch **before** PR #127 (hardened images) and #133 (nonce CSP) merged; `APP_ENV=development`, `APP_DEBUG=false`, `LOG_LEVEL=INFO` |
| Limits (Docker-applied, `environment.json`) | backend 2 vCPU / 2 GB, worker 1 / 1 GB, postgres 2 / 2 GB, redis 0.5 / 512 MB, frontend 1 / 1 GB (interim override file outside the repo, not the SHOP-076 profile) |
| Dataset | `perf-v1`, seed 20261201, database `eshop_perf`: 10,000 products, 500 customers, 5,000 orders (12,493 lines) |
| Tools | k6 v2.4.0 `grafana/k6@sha256:3d8e5c7f...796e`; Lighthouse 13.9.0; Chrome 158.0.8127.108; web-vitals 6.2.3; Node 26.0.0 |
| Commit | branch `perf/SHOP-081-performance-baseline` (`environment.json` records the exact SHA and dirty flag at record time) |
| Overlay changes | per-IP rate limits raised (the limiter still runs), assistant on with the mock provider |

## AC-030: API load (PRD 14.1, three consecutive runs, steady state only)

20 constant signed-in VUs, seeded weighted journey, think time 1 to 3 s, 2 min warm-up, 1 min ramp-up,
10 min steady state, 30 s ramp-down. About 6,050 requests per run, every response 2xx.

| Measure | Requirement | Run 1 | Run 2 | Run 3 | Median | Threshold | Result |
|---|---|---|---|---|---|---|---|
| Listing and search p95 | NFR-PERF-001 | 170.62 ms | 170.04 ms | 172.51 ms | **170.62 ms** | <= 300 ms | PASS |
| Product detail p95 | NFR-PERF-002 | 16.92 ms | 16.30 ms | 16.85 ms | **16.85 ms** | <= 200 ms | PASS |
| Cart and checkout p95 | NFR-PERF-003 | 26.63 ms | 23.02 ms | 25.36 ms | **25.36 ms** | <= 500 ms | PASS |
| Server errors and timeouts | NFR-PERF-004 | 0 % | 0 % | 0 % | **0 %** | < 1 % | PASS |

Realized request mix (listing / search / detail / compare / cart / checkout, %): run 1
34.5 / 25.1 / 20.4 / 5.3 / 11.1 / 3.7; run 2 35.5 / 24.8 / 20.4 / 4.4 / 11.3 / 3.7; run 3
35.5 / 24.5 / 19.6 / 5.3 / 11.6 / 3.6. Checkout is about 1.3 points under its 5 % because a VU
with an empty cart adds an item first (counted as a cart request); about 220 orders were placed
per run. Comparison is 2 to 4 parallel product-detail requests, as the comparison page loads them.

Background load (documented per run, `background-api-load-run*`): 1-minute load at start 2.39 /
3.07 / 2.05 (gate: 2.5 for run 1, then 4.0); during the run other containers used a mean of
12 / 11 / 18 % of one core and other host processes 39 / 35 / 38 % of one core (perf containers about
60 %). The machine was not idle but contention was below one core of eight.

## AC-026: import throughput (10,000 valid records, one worker)

Measured under heavy background load (load 26 to 34), end to end including dry run and queue:

| Run | Job rate (records/min) | End to end (records/min) | Status |
|---|---|---|---|
| 1 | 6,327 | 6,073 | succeeded, 10,000 created |
| 2 | 9,829 | 9,529 | succeeded, 10,000 created |
| 3 | 14,136 | 13,652 | succeeded, 10,000 created |

Median 9,529 per minute against >= 1,000: **PASS (conservative; loaded machine)**. To be repeated
on a quiet machine before AC-026 is marked verified.

## Checkout concurrency (NFR-REL-001)

50 distinct accounts, each sending the same purchase twice at the same instant with one idempotency
key, product with 10 units. Verified in PostgreSQL after each of three runs: stock exactly 0 and never
negative, 10 paid orders and 10 paid units, stock ledger -10, one order per idempotency key, order totals
equal line sums, payments equal totals, clients saw exactly the paid orders, replays returned the
same order, losers got 409 `out_of_stock`, no 5xx. **PASS x3** (`under-load/checkout-verify-run*.json`).
Correctness, not timing, so the machine load does not weaken it.

## AC-031: Lighthouse mobile and INP (loaded machine, old images)

Lighthouse medians of three runs (default mobile profile, simulated slow 4G, 4x CPU):

| Page | Performance (>= 85) | Accessibility (>= 90) | LCP (<= 2.5 s) | CLS (<= 0.1) | TBT (context) |
|---|---|---|---|---|---|
| Home | 94 PASS | 100 PASS | 3.10 s **FAIL** | 0 PASS | 12.5 ms |
| Listing | 98 PASS | 99 PASS | 2.34 s PASS | 0 PASS | 14.5 ms |
| Product | 94 PASS | 100 PASS | 3.05 s **FAIL** | 0 PASS | 13.5 ms |

INP is **not** taken from Lighthouse and TBT is not used as a substitute. Method: Playwright (Chrome,
Pixel 7 touch profile, 4x CPU slowdown, slow-4G network) performs 8 scripted taps, key presses and typing
per page while `web-vitals` `onINP` records it; three runs, median: home **96 ms**, listing **120 ms**,
product **104 ms** (<= 200 ms, PASS; 17 to 26 registered interactions per run; two facet taps and the
wishlist and gallery steps were skipped because their controls were not tappable).

AC-031 is therefore **FAIL on LCP for home and product** pending the open item below.

## Bottlenecks found and fixed

| Finding | Evidence | Fix (focused commit, with tests) |
|---|---|---|
| Home CLS 0.196, performance 84 | Lighthouse layout-shift: footer jumped out of the viewport when the streamed page replaced the short `loading.tsx` skeleton | `min-h-dvh` on the storefront loading state: CLS 0, score 94 |
| Synthetic images were 404 pages | `perf/<id>.jpg` files do not exist; each request rendered a Next 404 | Perf loader uses the storefront's `demo/placeholders/*.svg` (dataset hashes unchanged) |
| Listing LCP image lazy-loaded | Lighthouse: resource load delay 404 ms, "LCP resources shouldn't use loading=lazy" | First 4 cards load eagerly (`priority`) |

## Open items

1. **LCP of home (3.10 s) and product (3.05 s) exceeds 2.5 s.** Observed LCP is 0.6 to 0.9 s; the
   Lighthouse simulation inflates it with the CPU work that precedes the late, streamed content (about
   0.9 s of script evaluation scaled 4x). The streamed content waits on server-side data fetches
   (`cache: "no-store"`) behind the loading boundary, and #133 has since made every page route dynamic.
   The thresholds are not relaxed. The result must be re-measured on the final images on a quiet machine;
   if it still fails, the likely fix (cache or restructure the server reads behind the shell) is large and
   belongs in its own PR `perf/SHOP-081-lcp`.
2. NFR-PERF-007 (assistant, 5 VUs, 5 min): scripts verified by smoke (p95 666 ms on a loaded machine), the
   official three runs were not taken.
3. Re-run everything on the current `main` images and the Compose perf profile (#131); a manual
   quiet window of about 90 minutes is needed (`tests/performance/run.sh all`).
