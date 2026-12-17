# PE-1 performance baseline (SHOP-081, ADR-0024)

Reproduces the PRD section 14.1 measurements on the local reference environment PE-1: load
test, assistant test, checkout concurrency, import throughput, Lighthouse (mobile) and INP.
Results and method: `docs/evaluations/performance-baseline-2026-12.md`. Local only; nothing here
runs in pull request CI (the optional `perf.yml` is a manual, short smoke).

## Layout

| Path | Purpose |
|---|---|
| `run.sh` | Orchestrator: stack, seed, one test or the whole baseline (`all`), summaries |
| `compose.perf.yaml` | Compose overlay: `eshop_perf` database, image tags, subnet, raised per-IP limits, assistant on (mock) |
| `k6/api-load.js` | PRD 14.1 workload: 20 VUs, seeded weighted journey, warm-up, ramp, steady state, think time |
| `k6/assistant.js` | 5 VUs for 5 minutes, mock provider, the AI evaluation queries |
| `k6/checkout-concurrency.js` | 50 simultaneous purchases (each sent twice, same idempotency key) of a product with 10 units |
| `k6/lib/` | Shared config and seeded generator, sign-in and CSRF, the six operations, the mix, the summary |
| `tools/import_run.py` | 10,000-row CSV import through the admin API; job rate and end-to-end rate |
| `tools/verify_checkout.py` | Database verification of the concurrency test (no oversell, idempotency, totals) |
| `tools/summarize.py` | Medians of the three runs against the thresholds |
| `tools/background.py`, `tools/sampler.py` | Background load before and during a run (the quiet-machine gate) |
| `tools/environment.py` | Hardware, limits, images, commit, dataset counts |
| `lighthouse/run.mjs` | Lighthouse CLI, mobile, home, listing and product, three runs, medians |
| `inp/measure.mjs`, `inp/steps.mjs` | INP with Playwright and `web-vitals` on scripted taps, keys and typing |
| `package.json`, `package-lock.json` | Lighthouse, `playwright-core`, `web-vitals` (pinned, lockfile) |

The dataset is `backend/perf/` (seed 20261201, version `perf-v1`): `python -m perf load --commerce`
loads 10,000 products, 500 customers and 5,000 orders; `python -m perf workload` writes the
seeded request pool the k6 scripts draw from. Both refuse any database not ending in `_perf`.

## Run it

Needs Docker with at least 8 GB for the Docker VM, `uv`, Node.js and Google Chrome. The host
must have at least 4 cores and 16 GB (PRD 14.1) and be otherwise **idle**: the runner refuses to
measure when the 1-minute load average or the other containers' CPU is high and records the
background load of every run.

```bash
export PERF_PROJECT=eshop-perf PERF_IMAGE_TAG=perf PERF_PORT_BASE=18700   # six consecutive free ports
export PERF_LIMITS_FILE=/path/to/pe1-limits.yaml    # until the Compose perf profile (SHOP-076) is used
export PERF_QUIET_WAIT_MIN=45                       # wait up to 45 min for a quiet machine
tests/performance/run.sh stack-up      # builds eshop-ai-{backend,frontend}:$PERF_IMAGE_TAG and starts the stack
tests/performance/run.sh seed          # 10,000 products, 500 customers, 5,000 orders; ANALYZE; administrator
tests/performance/run.sh all           # 3x load, 3x assistant, 3x concurrency, Lighthouse, INP, 3x import
tests/performance/run.sh summary       # medians against the PRD thresholds
tests/performance/run.sh stack-stop    # stops the containers (volumes and images are kept)
```

Single steps: `load N`, `assistant N`, `concurrency N`, `import N`, `lighthouse`, `inp`. With
`PERF_SMOKE=1` (and `PERF_OUT_DIR` elsewhere) every duration is shortened for a functional check;
smoke numbers are never reported. Private files (passwords, workload, large raw output) live in
`PERF_WORK_DIR` (default `~/.eshop-perf/<project>`, mode 700, outside the repository); small
JSON summaries go to `docs/evaluations/raw/`.

The PE-1 container limits are backend 2 vCPU / 2 GB, worker 1 vCPU / 1 GB, PostgreSQL 2 vCPU /
2 GB, Redis 0.5 vCPU / 512 MB and frontend 1 vCPU / 1 GB. The runner records the limits
Docker actually applied in `environment.json`.

## What the overlay changes, and why

- **Rate limits.** All limits are per client address and the load generator is one address, so
  the search (60 per minute), sign-in (5 per minute) and assistant limits would answer 429 and
  distort the measurement. They are raised, not removed: the limiter still runs on every request.
- **Environment.** `APP_ENV=development` with `APP_DEBUG=false` and `LOG_LEVEL=INFO` (production
  images, no debug). `production` is not used because it requires HTTPS and `Secure` cookies,
  and the perf tooling refuses to write to anything but a development or test environment.
- **Requests go straight to the backend** (`http://backend:8000` inside the Compose network), as
  PRD 14.1 says; the frontend is measured separately by Lighthouse and the INP script.

## Interpreting results

- Only the steady state is reported; the warm-up, ramp-up and ramp-down are tagged and excluded.
- Errors are HTTP 5xx and timeouts (30 s) over all requests. Expected 4xx answers (a product that
  became unavailable, a changed cart total) are counted separately as `business_rejections`.
- "Cart and checkout" is one latency group (NFR-PERF-003). Comparison is two to four parallel
  product-detail requests, as the comparison page loads them, and counts in the detail group.
- Operations that send several requests (comparison, mean 3) are drawn less often so the share of
  **requests** matches PRD 14.1; the realized mix is in every summary (`request_mix_percent`).
- INP is measured, not approximated: Lighthouse cannot report it in a lab run, and Total Blocking
  Time is never substituted. See ADR-0024 and the INP section of the evaluation.
