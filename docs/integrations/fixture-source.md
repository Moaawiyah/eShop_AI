# Integration: `fixture_source` (local fixture product source)

| Field | Value |
|---|---|
| Task | SHOP-058 |
| Status | Implemented; **disabled by default**; local only |
| ADR | [ADR-0017](../adr/0017-product-data-sources.md), [ADR-0003](../adr/0003-internal-sdk-and-provider-abstraction.md) |
| Code | `backend/app/integrations/product_data/external/`, `backend/app/integrations/product_data/fixture_source.py` |
| Fixture server | `tests/fixture_server/` (standard library, `127.0.0.1` only) |

This page is the **template for every external adapter page** required by ADR-0017 rule 1 and
the M5 Definition of Done. A real source needs its own `docs/integrations/<source>.md` with every
field below filled in **before** it is enabled. No real external provider is registered, contacted
or enabled by this task.

## Adapter record

| Field | `fixture_source` | Real adapter (to fill in) |
|---|---|---|
| Source name / provider id | `fixture_source` (Gatekeeper provider name) | |
| Official documentation URL | none: deterministic local server in this repository | |
| Licence and terms of use (date reviewed) | none apply: no third party; data is synthetic and owned by the project (reviewed 2026-12-16) | |
| Authorization basis | the project's own test server; no account, no key, no agreement needed | |
| Permitted fields and uses | `id`, `name`, `brand`, `category`, `price_cents`, `description`, `sku`, `gtin`, `mpn`, `image_url`; demos and tests only | |
| Redistribution limits | none (synthetic) | |
| Data retention limits | cached pages live at most `EXTERNAL_SOURCE_CACHE_TTL_SECONDS` (default 300 s) in Redis | |
| Rate limits and quotas | none enforced by the server; Gatekeeper policy `requests_per_minute` (default 30), `requests_per_hour` (500), `requests_per_day` (5000), `max_concurrency` (2) | documented limit minus a safety margin |
| `Retry-After` | honoured: the shared client waits (bounded by `HTTP_RETRY_MAX_RETRY_AFTER_SECONDS`, never beyond the total retry budget); a persistent `429` surfaces `RateLimited` with a clamped `retry_after` so a job backs off | |
| Attribution text and where shown | none required (synthetic data); a real source's text is shown wherever its data is displayed | |
| Credentials | none; a real key comes from environment variables and is never logged | |
| Owner approval reference | not applicable (no third party). **A real source requires written owner approval naming the source (ADR-0017); none exists.** | link to the approval |

## Behaviour

- Every request goes through the one shared `HttpClient`: SSRF guard (exact host allow-list,
  https only, public addresses), Gatekeeper decision before the request (flag, provider switch,
  operations, quotas, concurrency; denied calls send nothing), size cap, bounded retries.
- A page is cached (Redis key `eshop:cache:fixture_source:<digest>`, TTL
  `EXTERNAL_SOURCE_CACHE_TTL_SECONDS`, `0` disables) **only after** validation. A cache hit sends no
  request and charges no quota. A Redis error is a cache miss.
- Responses are untrusted: `application/json` only, at most `EXTERNAL_SOURCE_MAX_RESPONSE_BYTES`
  (default 1 MiB), strict Pydantic schemas (unknown fields, floats, booleans or numeric strings
  for money are rejected, never coerced), at most 200 items per page, at most
  `EXTERNAL_SOURCE_MAX_PAGES` pages, repeated cursors and duplicate ids rejected.
- Wire format: `GET /v1/products` and `GET /v1/prices`, optional `?cursor=`, answer
  `{"items": [...], "next_cursor": "<token>" | null}`. Mapping: `WireProduct` to `ProductRecord`,
  `WirePrice` to `PriceRecord` (integer USD cents).
- Failures map to the integration error taxonomy (transient: `Timeout`, `RateLimited`,
  `Unavailable`; permanent: `InvalidResponse`, `ResponseTooLarge`; `PolicyDeniedError`).

## Enabling the fixture source locally

All of the following are required; removing any one denies the call with zero requests
(`backend/tests/integration/test_external_source_enablement.py`).

```bash
# 1. Start the fixture server (loopback only) in its own terminal
cd tests && python3 -m fixture_server --port 8765

# 2. Backend environment (e.g. in your untracked .env)
FEATURE_EXTERNAL_PRODUCT_SOURCES=true
INTEGRATION_ENABLED_PROVIDERS=fixture_source
INTEGRATION_ALLOWED_HOSTS=127.0.0.1
INTEGRATION_ALLOW_LOOPBACK_HTTP=true          # plain http to loopback; rejected in staging/production
EXTERNAL_SOURCE_FIXTURE_BASE_URL=http://127.0.0.1:8765
GATEKEEPER_PROVIDERS={"fixture_source":{"enabled":true,"requests_per_minute":60}}
```

`INTEGRATION_ALLOW_LOOPBACK_HTTP=true` is refused at start-up when `APP_ENV` is `staging` or
`production`, or when any allowed host is not `127.0.0.1`, `localhost` or `::1`. By default all of
these are unset or `false`.

The adapter is reachable from code as `app.state.integrations.external_sources["fixture_source"]`
(a `ProductDataSource`). No scheduled job, API route or UI uses it yet: the optional
`external_product_sync` job was left out because the worker does not wire the HTTP client yet; a
later task adds it together with the first approved real source.

## Fixture server scenarios

`tests/fixture_server/` serves a deterministic five-product dataset in pages of two. Prefix the
base URL path with `/s/<scenario>` to inject a failure: `rate-limit-once` (429 + `Retry-After: 1`
once), `rate-limit-always` (`Retry-After: 120`), `error-once`, `error-always` (503), `slow`
(delays), `flaky` (deterministic 503/timeout cycle), `malformed`, `wrong-shape`, `float-price`,
`wrong-content-type`, `oversized`, `cursor-loop`, `redirect-metadata` (302 to a metadata address).
`/_stats` and `/_reset` expose and clear request counters. Recorded responses used by contract tests
without any socket are in `backend/tests/fixtures/external_source/`.

## Adding a real adapter (checklist)

1. Owner approval in writing for a named, free source whose terms permit this use; fill in the
   table above in a new `docs/integrations/<source>.md`.
2. Subclass `HttpProductSource`, set `name`, adapt paths and wire models; register it in
   `integrations/registry.py`; credentials from environment variables only.
3. Add the exact host to `INTEGRATION_ALLOWED_HOSTS` and a Gatekeeper policy with the documented
   limits minus a safety margin; keep the flag and schedule off until approved.
4. Contract tests with recorded fixtures only; CI never calls the live source.
