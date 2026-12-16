"""Product import module (SHOP-055; ARCHITECTURE 3.3): CSV and JSON upload, dry run, confirmed
import jobs, price history input and retry.

Flow: `POST /admin/imports/dry-runs` stages the uploaded file and reports row problems and
duplicates without writing to the catalog; `POST /admin/imports` confirms a staged file and
enqueues the `import_products` job (ADR-0016), which a worker runs in per-batch transactions
through the public catalog interface (`CatalogImportWriter`). The module touches no catalog
or inventory table. Only the composition root (`app.api.router`, `app.handlers`) uses it.
Imported text is untrusted data (NFR-SEC-007, NFR-AI-002): stored as plain text, never HTML.
"""
