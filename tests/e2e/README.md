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
| `specs/` | `auth`, `session`, `security`, `security-rate-limit`, `browse`, `filters`, `product`, `compare`, `a11y`, `responsive`, `cart`, `wishlist`, `checkout`, `idempotency`, `concurrency`, `orders`, `account`, `commerce-pages` |
| `support/` | Fixtures (synthetic customer, discovered catalog facts), API helpers, axe scan, overflow, stock and card-field checks (`expectNoCardFields` is reused by the checkout specs) |
| `compose.e2e.yaml` | Raises only registration and search limits; caps the back-off at 60 s |

`support/commerce.ts` (API shoppers, cart and order helpers) and `support/checkout-ui.ts` (checkout form
helpers) serve the commerce specs. They use only the eight cheapest in-stock products (random per test; re-seed a long-lived stack); `concurrency` drains one
low-stock product per run and skips when none is left (re-run `python -m app.seed demo` to restore stock).
Sign in through the API (`signedInPage`) unless sign-in is the subject: sign-ins are charged to a per-address
limit up front, so never sign in many clients in parallel (`apiShoppers` signs in sequentially).
