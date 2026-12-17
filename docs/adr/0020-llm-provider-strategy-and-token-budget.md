# ADR-0020: LLM Provider Strategy, SDK Choice and Token Budget

| Field | Value |
|---|---|
| Status | Accepted |
| Date | 2026-12-16 |
| Deciders | Project owner (M6 scope pre-authorized; confirmed at M6 acceptance, 2026-12-17) |
| Jira | SHOP-064 (resolves UD-06; records the SHOP-072 and SHOP-074 decisions) |

## Context

M6 adds an AI shopping assistant. The project forbids paid AI APIs until the
owner approves them (CLAUDE.md section 12), requires provider-independent
LLM access (ADR-0002, ADR-0003, `.claude/rules/ai-mcp.md`) and a global
token budget enforced through Gatekeeper (NFR-AI-013 to NFR-AI-015,
NFR-AI-017, NFR-COST-006). UD-06 asks which providers are supported, how the
budget is set, and whether a vendor SDK or raw HTTP is used.

Constraints that shape the decision:

- Every automated test and CI run must be deterministic and make no network
  call (NFR-TST-002).
- All outbound HTTP already goes through the SSRF-guarded `httpx2` stack and
  the Gatekeeper (ADR-0003, ADR-0016/0017 conventions, SHOP-053/054).
- The Gatekeeper token budget (`AI_TOKENS_PER_REQUEST`, `_SESSION`, `_DAY`,
  SHOP-054) already exists; `.env.example` additionally carried a stale
  placeholder `AI_DAILY_TOKEN_BUDGET` (a documented conflict).
- Claude Opus 5.5 behaviour that the request shape must respect: thinking
  cannot be disabled and counts toward output tokens, no assistant prefill,
  structured output through `output_config.format`, `stop_reason` values such
  as `refusal` and `max_tokens` must be checked before reading content.

## Decision

1. **Port and default.** The LLM is reached only through a provider-independent
   port in `backend/app/integrations/llm/` (`generate_structured`,
   `generate_text`, usage accounting). The deterministic **mock provider is
   the default** (`LLM_PROVIDER=mock`) and the only provider used in tests
   and CI.
2. **First real adapter.** An adapter for the Anthropic Messages API is
   implemented but **disabled by default and never called in tests or CI**
   (tests use `httpx2.MockTransport`). A local open-weight runtime is a
   possible future adapter, not part of M6.
3. **SDK, not raw HTTP.** The adapter uses the official `anthropic` SDK
   constructed with our SSRF-guarded `httpx2` client (measured in
   "Dependency evaluation"):
   - `anthropic.AsyncAnthropic(api_key=<SecretStr value>, base_url=<constant>,
     http_client=<httpx2.AsyncClient on build_transport(...)>, max_retries=0)`;
     `base_url` is a code constant (not configurable), the key is passed
     explicitly so the SDK never falls back to its own credential discovery,
     and `ANTHROPIC_BASE_URL` is overridden by the explicit argument.
     `ANTHROPIC_CUSTOM_HEADERS` is NOT overridden by it (the SDK merges it
     into the default headers), so the adapter constructor rejects a
     non-empty value and a test covers it.
   - `anthropic` is imported in exactly one module
     (`integrations/llm/anthropic_adapter.py`, lazy import), enforced by an
     import-linter contract; SDK types never leave the adapter.
   - Retries are owned by our bounded policy (`retry_call`, honouring
     `retry-after`), not the SDK.
   - Fallback: raw HTTP through the shared `HttpClient` only if a later SDK
     release stops accepting an `httpx2` client; this is a reconsideration
     condition, not a current need.
4. **Gatekeeper around every call.** One wrapper class is the only choke point
   to the SDK. Per call: `check_tokens(TokenScope(provider, session_id),
   estimate)` where estimate = conservative input estimate + output cap;
   `check(provider, "generate")` for request quota and concurrency; the SDK
   call; then `record_tokens(scope, actual, reserved=estimate)` and the
   concurrency release in `finally` (an exception records 0 to release the
   reservation). Actual = input + output + cache creation + cache read tokens
   from the response `usage`. A denied check makes **zero HTTP requests**
   (tested with a transport that asserts no request).
5. **Request shape (Opus 5.5).** Default model `claude-opus-5-5`, configurable
   through `LLM_MODEL`, validated as an exact model ID without a date suffix.
   `output_config.effort` is configurable (`LLM_EFFORT`, default `low` for the
   intent and explanation calls). No `thinking: disabled`, no forced
   `tool_choice`, no assistant prefill. Structured output uses
   `output_config.format` with a JSON schema generated from the Pydantic
   model, and the result is **validated again with Pydantic server-side**
   (retry once, then reject, then the non-AI fallback). `stop_reason` is
   checked before content is read: `refusal`, `max_tokens` and any value other
   than a normal end are a failed generation. Usage including cache token
   fields is recorded for the budget. Output cap 800 tokens
   (`AI_MAX_OUTPUT_TOKENS`), timeout 30 s (`AI_REQUEST_TIMEOUT_SECONDS`).
6. **The model has no tool authority.** The LangGraph graph calls MCP tools
   deterministically (ADR-0021); the model only returns validated structured
   output (intent, explanation). No tool definitions are sent to the model,
   so an injected instruction cannot trigger a tool call.
7. **Enabling a real provider requires ALL of:**
   (a) `LLM_PROVIDER=anthropic`; (b) `LLM_API_KEY` set from the environment or
   a managed secret (never committed, never logged); (c) the typed flag
   `FEATURE_EXTERNAL_LLM=true` (new, default `false`, ADR-0009), kept separate
   from `FEATURE_EXTERNAL_PRODUCT_SOURCES` because the latter is a
   product-data switch that Gatekeeper currently applies to every external
   provider; (d) the provider enabled in the Gatekeeper policy and listed in
   `INTEGRATION_ENABLED_PROVIDERS`; (e) a non-zero real-provider daily budget
   (below). **Project owner approval of paid usage is required before any of
   these is set.** Startup validation (NFR-AI-017) refuses to start when
   `anthropic` is selected without all of them.
8. **Token budget.** The Gatekeeper names stay authoritative:
   `AI_TOKENS_PER_REQUEST` (4,000), `AI_TOKENS_PER_SESSION` (20,000),
   `AI_TOKENS_PER_DAY` (200,000, ordered request <= session <= day). The mock
   consumes synthetic tokens against the same limits so budget tests are
   deterministic. Because those limits are validated as >= 1, the "real
   providers may spend nothing" default needs its own value: the Gatekeeper
   gains `AI_REAL_PROVIDER_TOKENS_PER_DAY` (default `0`, must not exceed
   `AI_TOKENS_PER_DAY`), applied as the daily cap of every non-mock provider
   scope; 0 denies all real-provider spend. It is added with its tests in
   SHOP-065. Suggested starting values if the owner later enables a provider:
   request 4,000, session 20,000, day 100,000; cost is computed by the owner
   from then-current pricing (not assumed here).
9. **Stale placeholder resolved.** `AI_DAILY_TOKEN_BUDGET` is removed from
   `.env.example`; the Gatekeeper names above (plus the new real-provider
   cap) are the only budget settings. No code or other document referenced
   the placeholder.
10. **Degradation.** Budget exhaustion, a Gatekeeper denial, Redis
    unavailability (Gatekeeper fails closed), a disabled provider, a timeout
    or invalid output after one retry all lead to the non-AI keyword search
    with a notice (NFR-AI-015, NFR-REL-003, AC-044).
11. **Estimated spending cap.** Next to the token budgets, the real provider
    has an estimated daily spending cap in integer cents
    (`AI_REAL_PROVIDER_CENTS_PER_DAY`, default `0`), reusing the existing
    Gatekeeper spending-budget mechanism (`budget_cents_per_day` on the
    provider policy and its atomic Redis script). Prices are configurable
    integer cents per million tokens (`LLM_PRICE_INPUT_CENTS_PER_MTOK`,
    `LLM_PRICE_OUTPUT_CENTS_PER_MTOK`, default `0` because the provider is
    disabled; the owner enters current prices, none are assumed here). The
    cost reserved before a call is `ceil(estimated_input * input_price +
    output_cap * output_price) / 1,000,000`; it is settled to the actual cost
    from `usage` afterwards (cache tokens priced as input) and released on
    failure. Both budgets (tokens and cents) are reserved atomically before
    the call, so concurrent requests cannot exceed either one. A concurrency
    test is required in SHOP-065: N parallel calls against a cap that fits
    fewer than N must allow no more than the cap and deny the rest, for both
    tokens and cents. A non-zero cents cap and non-zero prices are part of the
    activation policy below.
12. **Real-provider activation policy.** A real provider is active only when
    ALL hold: `LLM_PROVIDER=anthropic`; `LLM_API_KEY` set from the environment
    or a managed secret; `FEATURE_EXTERNAL_LLM=true`; the provider enabled in
    the Gatekeeper policy and listed in `INTEGRATION_ENABLED_PROVIDERS`;
    `AI_REAL_PROVIDER_TOKENS_PER_DAY` > 0; `AI_REAL_PROVIDER_CENTS_PER_DAY` > 0
    with non-zero prices; and **explicit project owner approval of paid
    usage**. Startup validation refuses any partial combination.
13. **SHOP-072 (semantic retrieval): evaluated, with its own ADR.** SHOP-072
    evaluates semantic retrieval and records the outcome in a new ADR. The
    preferred option is a local, free embedding model integrated with the
    existing PostgreSQL (no standalone vector database). It must measure
    retrieval quality, latency and resource use against the keyword-search
    baseline (PostgreSQL full-text and trigram, ADR-0011, plus the curated
    synonym map in the intent parser) on a fixed dataset. It is deferred with
    documented evidence if it needs paid APIs, an unapproved external service
    or unjustified infrastructure (for example a heavy runtime, a custom
    database image or a new extension without approval). Known concerns to
    measure: pgvector is a new technology; local models need runtimes such as
    onnxruntime or torch plus model weights; provider embeddings are paid.
    Until the ADR exists, the M6 approach is keyword search plus synonyms.
14. **SHOP-074 (real-provider evaluation run): excluded** until the owner
    approves paid API usage. When approved, it is a manual, budget-capped run
    outside CI; the suites in `tests/ai/` stay mock-only.
15. **Runtime safety** (conversation state, privacy, injection defences,
    streaming, cancellation) is decided in
    [ADR-0022](0022-ai-assistant-runtime-safety.md).

## Dependency Evaluation

Measured on 2026-12-16 against the current `backend/uv.lock` (55 packages)
in a throwaway copy (`uv add langgraph mcp anthropic`; `uv add` has no
`--dry-run` flag in uv 0.11.10, so the lock was resolved in a temporary
directory and nothing is committed by this PR). Licences were read from the
wheel metadata.

| Package | Resolved version | Licence |
|---|---|---|
| `langgraph` | 1.3.3 | MIT |
| `mcp` | 2.3.0 | MIT |
| `anthropic` | 2.21.0 | Apache-2.0 |

- Lock grows from 55 to 95 packages (**+40**). Transitive additions beyond
  the three: attrs, certifi (MPL-2.0), charset-normalizer, distro,
  docstring-parser, httpcore, httpx, jiter, jsonpatch, jsonpointer,
  jsonschema, jsonschema-specifications, langchain-core, langchain-protocol,
  langgraph-checkpoint, langgraph-prebuilt, langgraph-sdk, langsmith,
  mcp-types, meteorjson (MPL-2.0 AND Apache-2.0 OR MIT), ormsgpack, pyjwt,
  python-multipart, pywin32 (Windows only), pyyaml, referencing, requests,
  requests-toolbelt, rpds-py, sniffio, sse-starlette, tenacity, urllib3,
  uuid-utils, websockets, xxhash, zstandard. All other licences are MIT,
  BSD or Apache-2.0 variants; the two MPL-2.0 packages are file-level
  copyleft, used unmodified. `opentelemetry-api`, `pydantic`, `anyio`,
  `starlette` and `uvicorn` are already locked and unchanged.
- **`httpx` (the original, not `httpx2`) IS pulled in**: `httpx 0.29.0` plus
  `httpcore 1.0.9` through `langchain-core` (via `langgraph`) and
  `langgraph-sdk`. `anthropic`, `mcp` and `langsmith` depend on `httpx2`
  (`langsmith` also on `requests`). The second HTTP stack is therefore a
  LangGraph internal; the application never calls it. Mitigations: an
  import-linter contract forbids `httpx`, `langchain*`, `langsmith`,
  `anthropic` and `mcp` imports outside their adapters, LangSmith tracing
  stays off (a test asserts the tracing environment variables are unset),
  and `backend/tests/no_network.py` blocks sockets in tests. `pip-audit`
  already runs in CI and covers the added packages.
- **Anthropic SDK source inspection (2.21.0 wheel) and probe**, run against
  the SDK in an isolated environment with `httpx2.MockTransport`:
  - `AsyncAnthropic(http_client=httpx2.AsyncClient)` is accepted (the SDK is
    built on `httpx2`; importing it does not import `httpx`); the request went
    through the supplied transport to `https://api.anthropic.com/v1/messages`.
  - `base_url` and `max_retries` are constructor arguments; with
    `max_retries=0` a 429, 529 and 401 each produced exactly one HTTP request
    (4 requests for 4 calls), so retries are ours.
  - Typed errors exist and were observed: `RateLimitError` (429),
    `OverloadedError` (529, subclass of `InternalServerError`),
    `AuthenticationError` (401), the `APIStatusError` base,
    `APIConnectionError`, and `APITimeoutError` (subclass of
    `APIConnectionError`; a transport timeout mapped to it). The
    `retry-after` header is available on `error.response`.
  - `usage` exposes `input_tokens`, `output_tokens`,
    `cache_creation_input_tokens` and `cache_read_input_tokens`;
    `stop_reason` includes `refusal` and `max_tokens`; `messages.create`
    takes `output_config`.
  - Environment hazards (read from source): `ANTHROPIC_BASE_URL` is used only
    when no `base_url` argument is given; `ANTHROPIC_CUSTOM_HEADERS` is merged
    into the default headers regardless of arguments; credential discovery
    runs only when no `api_key`/`auth_token` is given. The adapter passes
    `api_key` and `base_url` explicitly, uses a client with `trust_env=False`
    (no proxy variables) and refuses to start when `ANTHROPIC_CUSTOM_HEADERS`
    is set; tests cover each case.
- Rejected alternative to LangGraph: a plain-Python state machine. LangGraph
  is roadmap-approved and keeps the flow inspectable with explicit state and
  step bounds. The official MCP SDK is justified in ADR-0021.

## Alternatives Considered

| Alternative | Reason not chosen |
|---|---|
| Raw HTTP through the shared `HttpClient` | Hand-written request and error models drift from the API and cannot be verified against the live service under the no-paid-API rule; kept as the fallback if the SDK stops accepting `httpx2`. Its advantage (automatic policy and retry) is reproduced by the single wrapper. |
| Framework chat-model integrations (`langchain-anthropic`) | Adds a provider-specific layer inside the orchestration framework, bypasses the port and the Gatekeeper wrapper. |
| Mock only, no real adapter | Leaves the port unproven against a real API shape; the adapter is cheap and stays disabled. |
| Keep `AI_DAILY_TOKEN_BUDGET` beside the Gatekeeper names | Two sources of truth for one limit; the Gatekeeper already enforces its own. |
| Reuse `FEATURE_EXTERNAL_PRODUCT_SOURCES` for the LLM | A product-data flag would silently enable paid AI calls. |
| Model-driven tool calling | Gives the model tool authority; unnecessary for intent plus explanation and weakens the injection posture. |

## Consequences

**Positive**

- CI and local development need no key, network or spend.
- One choke point enforces budgets and the outbound policy for the SDK.
- Typed SDK errors and request fields reduce hand-written API code.

**Negative**

- +40 locked packages and a second HTTP stack (`httpx`) inside LangGraph
  internals; mitigated, not eliminated.
- The adapter cannot be verified against the live API without paid usage;
  correctness rests on recorded fixtures and the SDK types.
- A new Gatekeeper setting and flag must be added and tested in SHOP-065.

## Related Requirements and Tasks

- Requirements: NFR-AI-001, NFR-AI-003, NFR-AI-004, NFR-AI-012 to NFR-AI-017,
  NFR-COST-006, NFR-TST-002, NFR-REL-003, FR-AI-002, FR-SRCH-009, FR-AI-012.
- Tasks: SHOP-064, SHOP-065, SHOP-067, SHOP-072 (to be evaluated, own ADR), SHOP-074
  (excluded).
- Documents: `docs/ARCHITECTURE.md` sections 4 and 9, `docs/SECURITY.md`
  sections 9, 11 and 12, ADR-0002, ADR-0003, ADR-0009, ADR-0016.

## Reconsideration Conditions

- A paid provider is approved by the owner (set the budget values then).
- A new `anthropic` release no longer accepts an `httpx2` client, pulls a
  different HTTP stack, or its licence changes.
- `httpx` is imported by a package outside LangGraph, or `pip-audit`
  reports an unfixable advisory in the added packages.
- A free local runtime is approved (reconsider SHOP-072 and a local adapter).

## Amendments accepted (2026-12-17, subject to the M7 Batch A hardening)

These corrections come from the M6 security review (SHOP-067). The accepted decision text above is
unchanged; the owner accepted the amendments on 2026-12-17, subject to the M7 Batch A hardening. The code and `docs/SECURITY.md` already behave as described.

1. **Reservations on timeout or cancel (decision 4).** A reservation is charged at the reserved
   estimate when a call times out, is cancelled or is lost after the request was sent, and is
   released only when the request provably never left (denial, SSRF block, failed connect, HTTP
   error envelope). The wording "an exception records 0 to release" is replaced by this rule.
   A real provider response that reports zero input or zero output tokens is settled to the
   reserved estimate, never refunded.
2. **Retries (decision 3).** The adapter sets `max_retries=0` and there is no `retry_call`. The only
   retry is the single structured-output retry in `GatekeptLlm`, a separately budgeted provider
   call.
3. **Tracing.** LangSmith and LangChain tracing variables are refused at start-up by `Settings`
   validation in every entry point (API, worker, `app.mcp_server`), not only forced off in tests.
