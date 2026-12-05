# ADR-0013: Playwright and axe-core for End-to-End and Accessibility Tests

| Field | Value |
|---|---|
| Status | Accepted |
| Date | 2026-12-05 |
| Deciders | Project owner |
| Jira | SHOP-030 |

## Context

M3 requires end-to-end tests of the customer workflows CW-01 to CW-07 and
CW-09 (SHOP-039), automated accessibility checks with zero serious or
critical violations on customer pages (AC-032, NFR-ACC-001), checks that no
page contains card-number or CVV inputs (AC-013) and responsive behaviour
from 360 px to 1920 px (NFR-USE-001). PRD UD-12 asks for an end-to-end tool
and a load-testing tool; load testing is only needed in M7 (SHOP-081).

## Decision

**UD-12 (end-to-end part):** end-to-end tests use **Playwright Test**
(Apache-2.0), and accessibility checks use **axe-core** through
`@axe-core/playwright` (MPL-2.0). The load-testing tool remains open until
SHOP-081 (M7).

- The suite lives in `tests/e2e/` (cross-service tests, `.claude/rules/
  testing.md`) as its own npm project with a committed `package-lock.json`.
- It runs against the Docker Compose stack with the seeded demo catalog and
  synthetic customers created by the tests themselves; no external network
  calls and no real customer data.
- Projects: desktop Chromium (1280 px) and a mobile viewport (360 px wide,
  touch). CI runs Chromium only; Firefox and WebKit may be run locally.
- Accessibility: every customer page is scanned for WCAG 2.2 A and AA rules;
  the suite fails on serious or critical violations (AC-032).
- Traces, screenshots and videos are kept on failure only and uploaded as CI
  artifacts; they contain only synthetic data.

## Alternatives Considered

| Alternative | Reason not chosen |
|---|---|
| Cypress | No WebKit; parallelism and cross-origin flows are weaker; some features tied to a paid dashboard |
| Selenium WebDriver | More setup and slower, flakier waits; no built-in tracing |
| Frontend unit tests only (Vitest) | Cannot verify sessions, cookies, CSRF and checkout across the real stack |

## Consequences

**Positive**

- One tool covers browsers, mobile viewports, network inspection and
  accessibility scanning, with auto-waiting that reduces flakiness.
- Traces make CI failures reproducible locally.

**Negative**

- CI downloads a browser (cached) and starts the Compose stack, adding
  several minutes to the end-to-end job.
- A second npm project (`tests/e2e/`) with its own dependency updates.

## Related Requirements and Tasks

- Requirements: AC-013, AC-014, AC-032, NFR-ACC-001, NFR-USE-001, NFR-TST
- Tasks: SHOP-030, SHOP-039; load testing: SHOP-081
- Documents: `.claude/rules/testing.md`; `docs/DEVELOPMENT.md`

## Reconsideration Conditions

- End-to-end runtime in CI exceeds 15 minutes despite sharding.
- Flaky-test rate stays above 2% of runs over a month.
