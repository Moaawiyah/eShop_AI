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
| `specs/` | `auth`, `session`, `security`, `security-rate-limit`, `browse`, `filters`, `product`, `compare`, `a11y`, `responsive`, `known-defects` |
| `support/` | Fixtures (synthetic customer, discovered catalog facts), API helpers, axe scan, overflow, stock and card-field checks (`expectNoCardFields` is reused by the checkout specs) |
| `compose.e2e.yaml` | Raises only registration and search limits; caps the back-off at 60 s |

Cart, wishlist, checkout and order specs slot into `specs/` and reuse `support/`.
