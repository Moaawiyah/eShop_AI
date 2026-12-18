# ADR-0024: Load-Testing and Web Vitals Tooling

| Field | Value |
|---|---|
| Status | Accepted |
| Date | 2026-12-17 |
| Deciders | Project owner (M7 direction: prefer k6), accepted 2026-12-17 |
| Jira | SHOP-081 |

## Context

UD-12 left the load-testing tool open until M7 (the end-to-end tool was decided in ADR-0013).
PRD 14.1 defines the PE-1 load model: 20 constant virtual users with a seeded, weighted
journey over signed-in sessions, 1 to 3 s seeded think time, a 2 min warm-up, ramp-up, 10 min
steady state and ramp-down, p95 and error rate measured at the load generator over the
steady state only, and a median-of-three pass rule. NFR-PERF-005 requires LCP, CLS **and
INP** on the mobile Lighthouse profile, and NFR-PERF-006 requires Lighthouse performance and
accessibility scores. A Lighthouse lab run cannot measure INP: it needs real user
interactions. The tools must be free, reproducible without an installation on the developer
machine, and permissively licensed (CLAUDE.md sections 4 and 6, `security.md` supply chain).

## Decision

1. **Load generator: k6**, run from the `grafana/k6` container image **pinned by digest**
   (v2.4.0, AGPL-3.0 for the tool itself; the project only runs it and ships no k6 code, so
   no licence obligation attaches to the repository). Scripts are plain JavaScript under
   `tests/performance/k6/`. They run inside the Compose network against `backend:8000`,
   outside the PE-1 container limits, as PRD 14.1 requires. No local installation is needed.
2. **Determinism:** the request pool comes from `python -m perf workload` (same seed, same
   pool); each virtual user draws from its own seeded generator (dataset seed, run number,
   VU number), so the weighted journey and the think times are reproducible. k6 has no
   seedable `Math.random`, so the scripts carry a small mulberry32 generator.
3. **Web Vitals:** Lighthouse CLI (Apache-2.0, pinned in `tests/performance/package.json`
   and its lockfile) with the default mobile profile and simulated throttling, three runs per
   page, median reported, for performance and accessibility scores, LCP and CLS. **INP is not
   taken from Lighthouse and no other metric is substituted for it:** it is measured with
   Playwright (already used for end-to-end tests) driving real taps, typing and key presses
   in a mobile-emulated Chromium with 4x CPU slowdown, collected by the `web-vitals` library
   (Apache-2.0) `onINP`, three runs per page, median reported. Total Blocking Time is
   reported next to it as context only, never as INP. If the method cannot produce an INP
   value, the result is recorded as NOT VERIFIED.
4. **Where it runs:** local only (`tests/performance/run.sh`). The optional CI workflow is
   manual (`workflow_dispatch`) and runs a short smoke only; a long performance job never
   runs in pull request CI. Results are recorded in `docs/evaluations/`.
5. **Environment fidelity:** the stack runs the production images with the PE-1 limits. The
   perf overlay changes only the database name, image tags, subnet, the per-IP rate-limit
   values (the limiter still executes on every request) and enables the assistant with the
   mock provider.

## Alternatives Considered

| Alternative | Reason not chosen |
|---|---|
| Locust | Python load generation is limited by the interpreter on one machine, so the generator could distort the 20 VU measurement; adds Python dependencies. |
| Artillery | Node-based, heavier per virtual user; YAML flows make the seeded weighted journey and per-VU state awkward. |
| JMeter / Gatling | JVM stack, XML or Scala projects and a large install; no benefit for a 20 VU model. |
| wrk, hey, Vegeta | No scripted sessions, CSRF handling, think time or per-VU state. |
| Lighthouse for INP (TBT as proxy) | TBT is a different metric; PRD 14.2 names INP. Not accepted as a substitute. |
| Lighthouse user flows (timespan mode) | Reports INP only for interactions scripted through Puppeteer, with the same lab limits and another dependency; Playwright plus `web-vitals` is simpler and already in use. |
| Real-user monitoring | Needs a public deployment and users; out of scope. |

## Consequences

**Positive**

- One free tool per concern, no installation beyond Docker and Node; every measurement is
  reproducible from the repository (digest, lockfile, seed).
- INP is measured as a real metric instead of being approximated.

**Negative**

- k6 is AGPL-3.0: it is only executed, never vendored or linked.
- Lab INP depends on the scripted interactions and the CPU slowdown factor; it is a lab value,
  not a field value, and the method is documented with the result.
- A one-machine baseline on a shared developer laptop is sensitive to background load; every
  run records the load and is repeated three times.

## Related Requirements and Tasks

- Requirements: NFR-PERF-001 to 009, AC-026, AC-030, AC-031, NFR-REL-001, UD-12.
- Tasks: SHOP-081 (SHOP-112 reuses the scripts at scale).
- Documents: `docs/PRD.md` section 14, `docs/ARCHITECTURE.md` section 10,
  `tests/performance/README.md`.

## Reconsideration Conditions

- The load model outgrows one generator on one machine (SHOP-112 at scale, a staging environment):
  move to k6 Cloud or distributed k6 (a paid option needs owner approval) or to the Kubernetes
  operator in kind.
- The k6 licence or image provenance changes, or the pinned digest stops being available.
- Lighthouse or `web-vitals` change the INP definition or the mobile profile enough to invalidate
  the recorded baseline (rerun the baseline and record both).
- Real-user data exists (a public deployment with owner approval): prefer field INP over the lab
  value.
