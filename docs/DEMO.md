# Demo Script (5 to 8 minutes)

A guided tour of eShop_AI for a reviewer or an interview. Everything runs on one laptop with Docker: no
cloud account, no paid API, no real payment. The assistant runs on a **deterministic mock provider**, all
data is **synthetic** and the payment is **simulated**. Screenshots of each step are in
[screenshots/](screenshots/) (index in the [README](../README.md#screenshots)).

## Before the demo (2 minutes, once)

```bash
git clone https://github.com/Moaawiyah/eShop_AI.git && cd eShop_AI
scripts/up.sh --seed          # builds the images, migrates, seeds the demo catalog, waits until healthy
```

Storefront <http://127.0.0.1:3000>, API docs <http://127.0.0.1:8000/api/v1/docs>, mail catcher
<http://127.0.0.1:8025>. The script generates throwaway secrets into a git-ignored env file; nothing is
printed. A fresh clone took about 40 s to start on a warm Docker cache (measured, see the release notes).

Create a back-office account (synthetic, throwaway; the command asks for a passphrase of 12 characters or more, never reuse a real one):

```bash
docker compose -p eshop exec backend \
  python -m app.manage create-admin --email demo-admin@example.com --display-name "Demo Admin"
```

For the MFA step only: generate a key with the command in
[DEVELOPMENT.md section 2](DEVELOPMENT.md) (`Fernet.generate_key()`), put it in your ignored env file as
`MFA_ENCRYPTION_KEY=...` and run `scripts/up.sh` again (it never overwrites the file). Without a key the MFA
endpoints answer `503 mfa_not_configured` and everything else works.

Prepare a CSV for the import step (60 valid rows and one invalid row show the dry run):

```bash
python3 - <<'PY' > /tmp/demo-products.csv
print("external_id,name,brand,category,price_cents,gtin,mpn")
for n in range(60):
    print(f"demo-{n},Demo Product {n},DemoBrand,laptops,{10000 + n * 100},,DM{n}")
print("demo-bad,Bad price row,DemoBrand,laptops,12.50,,DMX")
PY
```

## Script

| Min | Step | What to do and say |
|---|---|---|
| 0:00 | Storefront and search | Open the home page: eight categories, light and dark theme toggle. Open **Laptops & Computers**: filter by brand and availability (facet counts equal the results; the URL keeps the filters). Availability shows *In stock / Low stock / Out of stock*, never exact counts. |
| 1:00 | Typos and synonyms | Search `notebook` (finds laptops through the category-alias glossary), `cell phone` and `television`, then a typo such as `ultrabok`. Say: search is PostgreSQL full text with trigram fuzzy matching and a reviewed glossary, no external service ([ADR-0023](adr/0023-semantic-retrieval-for-the-shopping-assistant.md), [evaluation](evaluations/search-synonyms-2026-12.md)). |
| 2:00 | Assistant | Open **AI assistant**, ask `I need a laptop for video editing under $1,500`. Point at the budget chip and the product cards: prices and availability come from the live catalog, every product shown exists and is active and inside the budget. Say: **mock provider**, no network, no cost; the model has no tool authority and the injection suite (34 cases) runs in CI. |
| 3:00 | Cart and simulated checkout | Add a product, register and sign in (use an `@example.com` address). Checkout: address, shipping, then the simulated payment (Approved / Declined / Processing error). Read the notice "Payments are simulated"; there is no card field anywhere. Place the order and show the confirmation and the order history with simulated tracking. |
| 4:00 | Back office | Sign in as the administrator: dashboard (simulated sales), product editor, inventory with adjustments. Say: four roles, permission checks on the server for every route, an append-only **audit log** (open `/admin/audit`: one entry per write). |
| 4:45 | MFA | `/admin/account`: set up TOTP two-factor authentication (do not show the setup key on screen share). Say: secrets are encrypted at rest, recovery codes are single use, sign-in then asks for a code. |
| 5:15 | Imports and jobs | `/admin/imports`: upload `/tmp/demo-products.csv` with source `demo-script`, **Check file** (dry run: nothing is written, the bad row is reported with its row number), then **Confirm import**. Open the job detail (attempts, row errors, retry) and `/admin/jobs` and the dead-letter queue. Say: a PostgreSQL-backed job runner with a separate worker. |
| 6:00 | Price sync | `/admin/price-sync`, **Run sync now**: simulated prices (labelled), small changes apply at once, large ones are held for approval. Approve one, open its price history. |
| 6:30 | Security and CI story | Show [CICD_PIPELINE.md](CICD_PIPELINE.md): required checks (`CI result`, `Gitleaks`, `Security result`) fail closed; Gitleaks, pip-audit, npm audit and Trivy (images and config) with SBOMs; 80% coverage gate on seven critical modules; negative tests that proved each gate blocks a merge ([evaluation](evaluations/ci-cd-2026-12.md)). Images are non-root and read-only with all capabilities dropped (`python3 tests/e2e/stack/check_stack.py`). |
| 7:15 | Performance | [performance baseline](evaluations/performance-baseline-2026-12.md): listing and search p95 169 ms, product detail 16 ms, cart and checkout 23 ms, 0% errors, 10,000-record import at about 18,700 records/min, Lighthouse mobile 99 to 100. Say what the figures are: one shared laptop, not a capacity claim. |

Close with the limits: local only, mock AI, simulated payments, no cloud (M9 and later are planned). The shop also runs in a local
Kubernetes cluster with Argo CD and monitoring (M8, certified, not yet accepted); this script does not show it. Known gaps are listed in [releases/v0.2.0.md](releases/v0.2.0.md).

## Reset the demo data

Re-running `scripts/up.sh --seed` is safe (the seed is idempotent) but keeps orders, accounts and imports.
For a clean slate, delete the project's data volumes (this deletes all local demo data; the script asks you to
type the project name):

```bash
scripts/up.sh down --purge     # stops the stack and deletes its volumes
scripts/up.sh --seed           # fresh database, migrated and seeded
```

Stop without deleting anything: `scripts/up.sh down`.

## If something goes wrong

| Symptom | Fix |
|---|---|
| A port is in use | Export another port before the first run, for example `FRONTEND_PORT=13000 BACKEND_PORT=18000 scripts/up.sh --seed` (see `docs/DEVELOPMENT.md` section 7.3). |
| `up.sh` refuses: new secrets, old database volume | Restore the old env file or run `scripts/up.sh down --purge`, then start again. |
| The assistant shows the keyword-search banner | The assistant is disabled or the backend is degraded; check `/status` and `docker compose -p eshop logs backend`. |
| Smoke check of the whole stack | `python3 scripts/smoke_stack.py --base http://127.0.0.1:3000 --backend http://127.0.0.1:8000` |
