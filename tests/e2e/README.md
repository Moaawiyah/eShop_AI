# End-to-end and accessibility tests

Playwright Test and axe-core (`@axe-core/playwright`); see ADR-0013 and
`docs/DEVELOPMENT.md` section 10.4 for the full instructions.

```bash
# stack with the demo catalog and the e2e override (repository root)
docker compose -f compose.yaml -f tests/e2e/compose.e2e.yaml up -d --build --wait
docker compose -f compose.yaml -f tests/e2e/compose.e2e.yaml run --rm backend python -m app.seed demo

cd tests/e2e && npm ci && npx playwright install chromium
BASE_URL=http://127.0.0.1:3000 npm test
```

| Path | Content |
|---|---|
| `specs/` | `auth`, `session`, `security`, `security-rate-limit`, `security-search-limit`, `browse`, `assistant`, `filters`, `product`, `compare`, `a11y`, `responsive`, `cart`, `wishlist`, `checkout`, `idempotency`, `concurrency`, `orders`, `account`, `commerce-pages`, `password-reset`; back office (SHOP-046): `admin-products`, `admin-inventory`, `admin-orders`, `admin-audit`, `admin-accounts`, `admin-security`, `admin-a11y`, `admin-responsive`; staff on customer pages: `staff-pages` |
| `support/` | Fixtures (synthetic customer, discovered catalog facts), API helpers, axe scan, overflow, stock and card-field checks (`expectNoCardFields` is reused by the checkout specs) |
| `specs/assistant-fallback.spec.ts` | SHOP-078, NFR-REL-003, AC-044: runs in the `fallback` project against `frontend-degraded` (default `http://127.0.0.1:3100`, `FALLBACK_BASE_URL`). The `degraded` Compose profile adds a second backend and frontend on the same database with `AI_TOKENS_PER_REQUEST=100` and `AI_MAX_OUTPUT_TOKENS=50`, so the gatekeeper refuses every turn (`fallback_reason=budget_exhausted`) and the assistant shows the real keyword-fallback banner and live cards. Asserts the banner, cards from the backend, prices equal to the product page and API, and that search and category browsing still work, plus axe in both themes. Start it with `COMPOSE_PROFILES=degraded` (set `E2E_DEGRADED_ORIGIN`, `E2E_DEGRADED_FRONTEND_PORT` and `E2E_DEGRADED_PROXY_IP` next to a second stack). The stubbed test in `assistant.spec.ts` stays for the UI states |
| `specs/security-search-limit.spec.ts` | SHOP-083, NFR-SEC-015: runs in the `ratelimit` project against `frontend-limited` (default `http://127.0.0.1:3200`, `LIMITED_BASE_URL`). The `degraded` profile also starts `backend-limited` and `frontend-limited` with 5 searches per minute. Two visitors with real, different addresses (the worker container and the browser) show that server-rendered searches have a quota per visitor, that forged address headers do not help, and that a limited visitor sees the wait. Next to a second stack set `E2E_LIMITED_ORIGIN`, `E2E_LIMITED_FRONTEND_PORT` and `E2E_LIMITED_PROXY_IP` |
| `specs/csp.spec.ts` | SHOP-082, NFR-SEC-008: per-request nonce CSP on home, listing, product, sign-in and assistant: no `'unsafe-inline'` in `script-src`, every `<script>` in the served HTML carries the header's nonce (a second request gets a different one), no CSP violation, a nonce-less injected script is blocked, the stored theme is applied before first paint and the toggle still works |
| `compose.e2e.yaml` | Raises the registration, search and password reset limits; caps the back-off at 60 s; enables notifications and the Mailpit catcher for `password-reset` (needs `NOTIFICATION_ENCRYPTION_KEY` and `AI_KEY_SALT` in the env file, see below) |

`support/commerce.ts` (API shoppers, cart and order helpers) and `support/checkout-ui.ts` (checkout form
helpers) serve the commerce specs.

**CI artifacts (AC-036).** With `CI` set there is no trace, video, HTML report or page snapshot; a failed
job uploads screenshots and prints the full output only after a clean leak scan. A spec that shows a secret
on screen sets `test.use({ screenshot: "off" })`. Without `CI`, traces and the report are kept.

**Take `test` from `support/fixtures` (or `support/admin-fixtures`), never from `@playwright/test`.** Its
automatic fixtures record what the log leakage scan needs, including the browser's console, page errors and
failed requests (`E2E_BROWSER_LOG`, AC-036); `scripts/tests/test_e2e_capture.py` fails otherwise. They use only the eight cheapest in-stock products (random per test; re-seed a long-lived stack); `concurrency` creates its own low-stock product (an administrator receives exactly the low-stock threshold)
and archives it afterwards, so it never skips and never depends on seeded stock.

**Skips (SHOP-078).** CI fails on any skipped test that is not in `skip-allowlist.json` (project, title and
a reason per entry; today only the viewport-conditional `admin-responsive` tests). `scripts/check_skips.py`
reads the JSON report (`PLAYWRIGHT_JSON_OUTPUT_FILE`), fails on unexpected skips and on stale allowlist
entries (a test that ran although it is allowlisted), and lists flaky tests (passed on retry) in the job
summary. Never add a runtime `test.skip` for missing data: create the data in the test.

**Accessibility coverage (AC-032).** Light and dark axe scans: `a11y` (storefront), `commerce-pages`
(cart to account), `admin-a11y` (every admin page, and price history with long-named rows), `staff-pages` (the staff-account notice), `auth-a11y` (forgot-password, reset-password with a valid,
an invalid and a refused link, status) and `mfa-a11y` (admin account page and every two-factor screen:
password step, setup key, refused code, recovery codes, enabled state, sign-in challenge).
Sign in through the API (`signedInPage`) unless sign-in is the subject: sign-ins are charged to a per-address
limit up front, so never sign in many clients in parallel (`apiShoppers` signs in sequentially).

## Resilience and production stack checks (SHOP-078)

Two additions run on the same production-image stack as everything else.

**`resilience` project** (`specs/resilience.spec.ts`, helper `support/compose.ts`). Runs after every other project
(`dependencies`), with `workers: 1`, `fullyParallel: false` and `retries: 0`, because it stops Redis and pauses
PostgreSQL. An `afterEach` restores both even when a test fails. All waits poll an observable condition (no fixed
sleeps). Needs `COMPOSE_PROJECT_NAME`/`COMPOSE_FILE`/`COMPOSE_ENV_FILES` (as for administrators) and
`E2E_BACKEND_URL` (the published backend origin; `/health/*` is not proxied by the frontend).

| Test | Asserts |
|---|---|
| O1 Redis outage | Redis stopped: catalog search 200 and `/health/live` 200; `/health/ready` stays 200 (Redis is a non-critical check, ARCHITECTURE 12.5); sign-in, checkout and an assistant turn answer a safe 503 problem (correlation ID, `Retry-After`, no stack trace, DSN or driver text); checkout creates no order and `inventory_items.on_hand` is unchanged. After `start redis`: poll the session store, sign in again, the cart still holds the item, no orders, backend `RestartCount` unchanged |
| O2 PostgreSQL outage | `docker compose pause postgres`: `/health/ready` 503 `not_ready`, `/health/live` 200, an API call answers a safe 503; after `unpause` readiness and the catalog return 200 and the backend is not restarted |
| O3 worker and database outage | The same pause; afterwards an admin import job `succeeded`, the worker is `running`, `healthy` again and its `RestartCount` is unchanged |

Not implemented: O4 (kill the worker mid-job and see `lease_expired` then `succeeded`). No job type runs long enough to
be interrupted deterministically, and a test-only slow job would need a production code hook; reclaim is covered by
`backend/tests/integration/test_jobs_runner.py` and `test_jobs_fencing.py`. The assistant keyword fallback under a
Redis outage is not reachable through HTTP (the CSRF check needs the session store and answers 503 first); the
`fallback` project covers the real degradation.

**`stack/check_stack.py`** (standard library only; CI runs it after `up --wait`, before Playwright):
`docker compose ps -a --format json` and `docker inspect` assert every service healthy and `migrate` exited 0;
backend, worker, migrate and frontend non-root (configured and effective uid), `ReadonlyRootfs`, `CapDrop` ALL, no
`CapAdd`, `no-new-privileges`, not privileged; a write to `/` fails in backend, worker and frontend; every published
port binds `127.0.0.1`; backend and worker hold empty `POSTGRES_MIGRATION_PASSWORD`, `POSTGRES_SUPERUSER_PASSWORD`
and `MCP_POSTGRES_PASSWORD` and the frontend holds no database, Redis or encryption variables (names and emptiness
only, values are never printed); the worker's own healthcheck command fails for a stale or missing heartbeat file
(prepared in `/tmp`) and passes with the real one; the frontend sends the security headers (CSP stays in `csp.spec.ts`).

**`stack/check_fresh_catalog.py`** (standard library only; CI loads the demo data of every new stack through it):
it needs the home page to say that the catalog is empty, requests it while the load runs so that the frontend holds a
recent empty answer, and then allows one request, without a retry, to show categories and products.

**Admin MFA** (`specs/admin-mfa.spec.ts`, desktop): an administrator enrolls TOTP on `/admin/account`, a wrong code
is refused, then sign-in needs the second step, a replayed code and a reused recovery code are refused. The code is
computed in the test (`support/totp.ts`) from the secret on the screen at the server's clock (the backend `Date`
header): the server decides validity, so `page.clock` would not change the outcome. The next step is used for
sign-in, so the test never waits for a time step. Needs `MFA_ENCRYPTION_KEY` in the env file (`compose.e2e.yaml`
passes it to the backend); CI generates a throwaway one.

## Password reset (SHOP-057)

`password-reset` reads the reset email from Mailpit's HTTP API (`E2E_MAILPIT_URL`, default
`http://127.0.0.1:8025`, the `MAIL_UI_PORT` of the stack; loopback only). The override turns notifications on for
the backend and the worker and points the link at `E2E_FRONTEND_ORIGIN`; the Fernet sealing key is never in the
repository: generate a throwaway one into the env file before starting the stack (Compose refuses to start
without it):

```bash
sed -i "s|^NOTIFICATION_ENCRYPTION_KEY=.*|NOTIFICATION_ENCRYPTION_KEY=$(openssl rand -base64 32 | tr '+/' '-_')|" "$E2E_ENV_FILE"
```

CI does the same in the "Create the environment file" step of the End-to-end job.

The assistant's Redis keys are HMAC-derived from `AI_KEY_SALT` (SHOP-082), which the override requires as
well (Compose refuses to start without it). Generate a throwaway value into the same env file:

```bash
sed -i "s|^AI_KEY_SALT=.*|AI_KEY_SALT=$(openssl rand -hex 32)|" "$E2E_ENV_FILE"
```

## Back-office specs (SHOP-046)

| Spec | Covers |
|---|---|
| `admin-products` | AW-01: create a draft from the category schema (wrong type and bad SKU refused, required specs checked on activation), add a `/demo/` image, activate, find it on the storefront and on the audit page |
| `admin-inventory` | AW-05: low-stock filter, adjustment dialog with a reason, history, no negative stock (dialog and API), storefront availability category |
| `admin-orders` | AW-06: filter `paid`, processing, shipped, delivered, only valid steps offered, the customer sees status and tracking |
| `admin-audit` | AW-07: filter by actor, action, target and UTC range, before and after values, filters kept in the URL; AC-020: exactly one entry per UI write (product create, stock adjust, order transition, role grant) and no secret values |
| `admin-accounts` | Role grant and revocation (the grant revokes the old session), account disable and re-enable |
| `admin-security` | AC-019: 403 for a customer on admin reads and CSRF-valid writes, 401 anonymous, the not-authorized view, redirect to sign-in |
| `admin-imports` | AW-02/AW-03 (SHOP-055): CSV upload with an invalid row and a duplicate, dry run lists them and writes nothing, confirm, the worker's job ends `partially_succeeded`, the same file again creates 0; a failed import is retried as a linked attempt. Needs the `worker` service (part of the default stack) |
| `admin-import-review` | FR-IMP-009/017 (SHOP-061): a look-alike new product is held (the dry run lists it, the import writes nothing), the person decides side by side, "not a duplicate" releases it, *Retry failed records* imports only the released row as a linked job, the decision is then final; a confirmed duplicate stays skipped |
| `admin-jobs` | AW-03, AC-024, AC-047 (SHOP-056): a failed import job (a valid file naming a missing category, so the worker fails it permanently and it is dead-lettered) is opened from `/admin/jobs`, retried after confirmation as a linked job while the original stays listed, and a dead-lettered job is discarded; each write leaves one audit entry on `/admin/audit`. Also: hovered and focused primary, destructive and outline buttons pass axe colour-contrast in both themes, and job types stay on one line in the history and the dead-letter queue |
| `admin-price-history` | AW-04 (price history part), AC-025: two imports change a price; `/admin/price-history` shows old and new price, source, and the per-product filter narrows it |
| `admin-devops-readonly` | SHOP-082 (PR #126, PRD section 5): a user whose only role is DevOps Operator (registered, then `python -m app.manage grant-role --role devops_operator` through `support/admin-account.ts`) lands on `/admin/imports`, sees Imports, Price sync, Price history and Jobs in the nav, opens an import's details, errors and duplicates, the price-sync runs and approvals, and a failed job; sees no upload, confirm, retry, duplicate-decision, run, approve, reject or discard control; gets 403 `permission_denied` from direct POSTs (with CSRF token, Origin and session, so authorization is the cause) and nothing changes; axe (serious and critical) on those pages in both themes. Pending price approvals are not created (no 150 s sync run); the approve and reject controls are covered by the component test and the 403 checks |
| `admin-a11y` | axe on the admin pages (including imports, price sync, jobs, dead-letter queue and price history) in the light and dark theme; price history also with imported rows of long-named products |
| `staff-pages` | NFR-USE-002: a staff account on cart, checkout, orders, addresses, wishlist and account reads why it cannot shop and gets a link to the admin area; axe in both themes |
| `admin-price-sync` | AW-04 (SHOP-059): import 60 products into the source `e2e-price-sync`, run the sync now (the worker runs it with the seeded simulator), the latest run is listed, held changes above 30% show simulated prices; one is approved (price changes once, one simulated history row) and one is rejected (price and history unchanged). Reads `price_history` with `docker compose exec postgres psql`. The e2e override sets `PRICE_SYNC_PRODUCT_STATUSES=draft,active` because the import creates drafts (the product default is active only) |
| `admin-responsive` | No page overflow at 360 px and 1280 px (tables scroll in their own region), collapsible sidebar (desktop), keyboard drawer (mobile) |

`admin-products`, `admin-orders` and `admin-responsive` also run in the `mobile` project.

**Administrators.** `support/admin-account.ts` creates one synthetic administrator per Playwright worker
(`support/admin-fixtures.ts`) with `docker compose exec -T -e ESHOP_ADMIN_PASSWORD backend python -m app.manage
create-admin ...`. The password is random per run and reaches the container only through the environment of the
`docker` process; the email is unique per account, so a reused stack needs no cleanup. The worker signs in once
through the normal sign-in (a staff session with the stricter timeouts). Nothing secret is committed. The command
finds the stack through the standard Compose variables, so set them whenever the stack is not the default one:

```bash
# Disposable stack next to a developer stack (ports 13002, 18002, 55434, 56380; see docs/DEVELOPMENT.md 10.4)
export COMPOSE_PROJECT_NAME=eshop_e2e
export COMPOSE_FILE=$PWD/compose.yaml:$PWD/tests/e2e/compose.e2e.yaml
export COMPOSE_ENV_FILES=/path/to/e2e.env          # the env file the stack was started with
export FRONTEND_PROXY_SUBNET=172.30.0.0/24 FRONTEND_PROXY_IP=172.30.0.10 E2E_FRONTEND_ORIGIN=http://127.0.0.1:13002
cd tests/e2e && BASE_URL=http://127.0.0.1:13002 CI=true npm run test:ci
```

In CI the job sets `COMPOSE_FILE` and the workflow step exports `COMPOSE_ENV_FILES`.

**Isolation.** Each back-office spec creates its own category (two required specifications), product, shopper or
customer through the API and archives what it created, so it never changes the demo catalog the storefront specs
count and never buys the stock they use. `playwright.request.newContext` inherits the project `storageState`:
customer clients in these specs pass `storageState: ANONYMOUS` (`support/api.ts`), otherwise their sign-in would
replace the administrator's session. The "last administrator cannot be revoked" refusal is covered by the backend
tests only: it cannot be reached on a stack shared with other administrators without breaking the suite.
