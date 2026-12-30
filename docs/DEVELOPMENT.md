# eShop_AI — Development Guide

| Field | Value |
|---|---|
| Version | 0.2 |
| Jira | SHOP-004; setup and verification commands completed in SHOP-020 |
| Milestone | M0 to M7 complete, accepted 2026-12-19 (release `v0.2.1`); M8 complete, accepted 2026-12-30 with documented limitations; no milestone active |
| Last updated | 2026-12-30 |
| Related | [Architecture](ARCHITECTURE.md) · [Roadmap](ROADMAP.md) · [Security](SECURITY.md) · [Contributing](../CONTRIBUTING.md) |

> **Status:** the backend, the frontend and the basic Docker Compose stack
> exist (M1). A new contributor can clone, set up, run both applications and
> run every check using this guide alone. Commands marked **Available now**
> were verified; commands marked with a milestone become available when that
> milestone's tasks are done.

## 1. Principles

- **Local first** ([ADR-0006](adr/0006-local-first-incremental-cloud.md)):
  every feature runs on a developer machine at zero cloud cost, using demo
  data and mock providers. No cloud account is needed.
- **One project, separate environments:** the backend and frontend each
  have their own isolated dependency environment; nothing is installed
  globally beyond the prerequisite tools.
- **Reproducible:** lockfiles are committed and CI installs from them.
- Engineering rules live in `CLAUDE.md` and `.claude/rules/`; this guide
  covers setup and daily workflow.

## 2. Prerequisites

| Tool | Version | Purpose | Needed from |
|---|---|---|---|
| macOS on Apple Silicon (primary); Linux or Windows with WSL 2 should work | Current | Development host | Now |
| Git | Recent | Version control | Now |
| [uv](https://docs.astral.sh/uv/) | Recent | Installs Python 3.13, creates `backend/.venv`, installs locked dependencies | Now |
| Python | 3.13 (installed by uv; `.python-version`); 3.11+ for `scripts/` | Backend and repository scripts | Now |
| Node.js | 26 LTS (`frontend/.nvmrc`, `engines` `>=26 <27`); use nvm or fnm | Frontend | Now |
| npm | Bundled with Node.js | Frontend dependencies | Now |
| Docker Desktop (Compose v2.24 or newer, needed for the optional `env_file`) | Recent | Compose stack, PostgreSQL for native work and integration tests; optional local Gitleaks | Now |
| VS Code | Recent | Recommended editor (section 4) | Optional |
| kind, Helm, `kubectl` | Pinned in `deployment/kubernetes/versions.env` (section 7.4); `kubectl` comes with Docker Desktop | Local Kubernetes | M8, optional |
| Terraform | Pinned in `infrastructure/` | Infrastructure as code (offline checks only without approval) | M9 |

Install commands (macOS; see each tool's site for Linux and WSL):

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh   # or: brew install uv
brew install nvm                                    # or fnm; then: nvm install 26
# Docker Desktop: https://www.docker.com/products/docker-desktop/
```

Check the Node.js release schedule at
<https://nodejs.org/en/about/previous-releases> before pinning a version.

### 2.1 Apple Silicon Notes

- Use native arm64 builds of Python, Node.js and Docker.
- Prefer multi-architecture base images (`linux/arm64` and
  `linux/amd64`). If an image is amd64-only, emulation works but is slow;
  record such cases in the pull request.
- CI runs on `linux/amd64`; images are built for the CI platform there.
- Keep Docker's memory allocation at 4 GB or more once PostgreSQL, Redis
  and the applications run together.

### 2.2 Quick Start (first 15 minutes)

One command, Docker only (**available now**, SHOP-076; no cloud credentials, nothing leaves your machine):

```bash
git clone https://github.com/Moaawiyah/eShop_AI.git && cd eShop_AI
scripts/up.sh --seed        # env file with throwaway secrets, build, migrate, seed, wait for health
```

Then open <http://127.0.0.1:3000> (storefront with demo data) and <http://127.0.0.1:8025> (Mailpit).
Stop with `scripts/up.sh down` (keeps data). Modes, options and details: [section 7.3](#73-compose-modes-and-the-one-command-launch-shop-076).

Native run (**available now**):

```bash
git clone https://github.com/Moaawiyah/eShop_AI.git && cd eShop_AI
cp .env.example .env                  # required: database passwords (local placeholders)
docker compose up -d postgres         # PostgreSQL on 127.0.0.1:5432 (first start creates roles)

# Terminal 1: backend (http://127.0.0.1:8000)
cd backend && unset VIRTUAL_ENV
uv sync --locked                      # installs Python 3.13 and locked dependencies
uv run alembic upgrade head           # apply migrations as the migration role
uv run python -m app

# Terminal 2: frontend (http://127.0.0.1:3000)
cd frontend
nvm use                               # Node.js 26 (or: fnm use)
npm ci
npm run dev
```

Open <http://127.0.0.1:3000> and <http://127.0.0.1:3000/status> (shows
"Backend ready" when both apps run). Backend API documentation:
<http://127.0.0.1:8000/api/v1/docs>.

Docker alternative (**available now**; needs network for the image build and
the `.env` created above):

```bash
docker compose up --build -d          # then open http://127.0.0.1:3000/status
docker compose ps                     # postgres, backend and frontend healthy; migrate exited (0)
docker compose down                   # stop
```

Next: run every check once ([section 10.1](#101-run-all-checks-locally)).

## 3. Repository Layout

See `CLAUDE.md` section 5 and [ARCHITECTURE section 3](ARCHITECTURE.md#3-backend-architecture).
Directories other than `docs/`, `scripts/` and `.claude/` are empty until
their milestone.

## 4. VS Code

The repository ships `.vscode/settings.json` and `.vscode/extensions.json`.

- VS Code suggests the recommended extensions when you open the folder;
  nothing is installed automatically.
- Settings are workspace-wide and contain no personal paths. Personal
  settings belong in your user settings, not in the repository (other
  files under `.vscode/` are git-ignored).
- After the backend exists (M1), select the interpreter
  `backend/.venv/bin/python` with *Python: Select Interpreter*.
- After the frontend exists (M1), choose *TypeScript: Select TypeScript
  Version → Use Workspace Version* to use the project's TypeScript.
- Ruff formats and lints Python; Prettier formats TypeScript, JSON, CSS
  and Markdown; ESLint fixes are applied on save in the frontend.

## 5. Environments and Dependencies

### 5.1 Python (backend)

- uv manages the Python version, the virtual environment
  (`backend/.venv`, git-ignored) and dependencies.
- Add dependencies with `uv add <package>` (or `uv add --dev <package>`)
  from `backend/`; never use `pip install` in the project.
- `backend/uv.lock` is committed; CI runs `uv sync --locked`.
- `backend/.python-version` pins Python 3.13 (`requires-python` is
  `>=3.13,<3.14`). If it is missing, `uv python install 3.13` installs a
  uv-managed interpreter.
- Deactivate any other project's virtual environment first (`deactivate`
  or `unset VIRTUAL_ENV`). uv warns about a different active environment,
  ignores it and uses `backend/.venv`.
- Settings are read from environment variables and the repository-root
  `.env` (copied from `.env.example`). Environment variables take
  precedence, and invalid values stop start-up.
- Every new dependency needs a justification (purpose, maintenance,
  license, alternatives) in the pull request.

### 5.2 Node.js (frontend)

- Node.js 26 (Active LTS) is pinned in `frontend/.nvmrc` and the
  `engines` field of `frontend/package.json` (`>=26 <27`); with nvm run
  `nvm use` from `frontend/`.
- Install exactly the locked dependencies with `npm ci` from `frontend/`.
  `frontend/node_modules/` and `.next/` are local and git-ignored.
- Add dependencies with `npm install <package>` (or `--save-dev`) from
  `frontend/`; `package-lock.json` is committed; CI runs `npm ci`.

### 5.3 Repository Scripts

`scripts/` uses only the Python standard library and needs no virtual
environment. Run scripts with any Python 3.11+ interpreter, or through uv
without creating a project:

```bash
python3 scripts/validate_docs.py
uv run --no-project --python 3.13 scripts/validate_docs.py
```

### 5.4 Running Natively

| Item | Backend | Frontend |
|---|---|---|
| Start | `uv run python -m app` (`backend/`) | `npm run dev` (`frontend/`) |
| Default address | `127.0.0.1:8000` (`BACKEND_HOST`, `BACKEND_PORT`) | `localhost:3000` (`PORT=3001 npm run dev` changes it) |
| Reload on change | `uv run uvicorn app.main:create_app --factory --reload` | Built in (`next dev`) |
| Backend URL | n/a | `BACKEND_INTERNAL_URL`, read at runtime by the Next.js server; default `http://127.0.0.1:8000` |
| Trusted proxies | n/a | `TRUSTED_PROXY_ADDRESSES`, read at runtime by `frontend/server/trusted-proxy.cjs` (default empty: trust nobody); `npm start` and the container preload it, `next dev` does not (a developer reaching it directly can spoof `X-Forwarded-For`, locally harmless) |
| Before a stop | `DRAIN_FILE` (default `/tmp/draining`): while this file exists, every answer ends its connection | The same variable and default, read by the preload `frontend/server/drain.cjs`. Only the container loads it, not `npm start` or `next dev` |
| Logs | `LOG_FORMAT=console` for readable lines (default `json`), `LOG_LEVEL=DEBUG` | Terminal output |

- `ALLOWED_ORIGINS` (comma-separated, bare origins, no path or `*`) controls
  CORS and the `Origin` check on unsafe methods. Default when unset:
  `http://localhost:3000,http://127.0.0.1:3000`. Outside development
  (`APP_ENV=staging` or `production`) every origin must use `https://`.
  Add an origin only if you serve the frontend on another host or port.
- `CATALOG_IMAGE_HOSTS` (comma-separated DNS host names, default empty) lists the hosts
  whose `https` URLs administrators may reference as product images (SHOP-042). Without it
  only `/demo/...` asset paths are accepted. The backend never downloads images, and the
  frontend must also allow the host for `next/image` before such images render.
- Feature flags are described in section 6; restart the backend after a
  change.
- The frontend proxies `/api/v1/*` to the backend, so the browser only talks
  to the frontend origin.

## 6. Configuration and Environment Variables

- `.env.example` (committed) documents every planned variable with safe
  placeholders and the milestone in which it becomes supported.
- Create your local file with `cp .env.example .env`; it is optional because
  every supported setting has a safe default. The backend reads it (repository
  root); the frontend never does (set `BACKEND_INTERNAL_URL` in
  the shell if needed). `.env` and `.env.*` are git-ignored, except examples.
- Supported variables today: `APP_ENV`, `APP_DEBUG`, `BACKEND_HOST`,
  `BACKEND_PORT`, `ALLOWED_ORIGINS`, `SHUTDOWN_TIMEOUT_SECONDS`, `DRAIN_FILE`
  (default `/tmp/draining`, an absolute path; while it exists, every answer of the API ends its connection), `LOG_LEVEL`,
  `LOG_FORMAT`, `FEATURE_*`, `POSTGRES_*`, `DATABASE_*`, `REDIS_*`,
  `SESSION_*`, `ADMIN_SESSION_IDLE_TIMEOUT_MINUTES` (default 15, 1 to 240) and
  `ADMIN_SESSION_ABSOLUTE_TIMEOUT_HOURS` (default 8, 1 to 72; both never above the
  customer limits; SHOP-040), `MFA_ENCRYPTION_KEY`, `REAUTH_WINDOW_MINUTES` (default 10) and `ADMIN_MFA_REQUIRED` (default false locally, must be true in staging and production; SHOP-047, SHOP-082), `LOG_PSEUDONYM_KEY` (keys `account_ref` in security-event logs; required in staging and production, see below), `RATE_LIMIT_SESSION_WRITE_PER_MINUTE` (SHOP-048), `SESSION_MAX_PER_USER` (default 20; active sessions per account, the oldest end first), `RATE_LIMIT_GUEST_SESSION_PER_MINUTE` (default 60; new anonymous sessions per client address) and `RATE_LIMIT_GUEST_CART_WRITE_PER_MINUTE` (default 120; cart writes without sign-in), `CART_MAX_QUANTITY_PER_ITEM`, `WISHLIST_MAX_ITEMS`, `SHIPPING_STANDARD_CENTS`, `SHIPPING_EXPRESS_CENTS`, `FREE_SHIPPING_THRESHOLD_CENTS`, `BACKEND_INTERNAL_URL` and `TRUSTED_PROXY_ADDRESSES` (frontend) and `FRONTEND_PORT` (Compose). All others in `.env.example` are planned.
- Replace placeholder secrets with generated values:
  `python3 -c "import secrets; print(secrets.token_urlsafe(48))"`.
- Back-office MFA (SHOP-047) needs an encryption key for the stored TOTP secrets. Generate
  one locally and put it in your ignored `.env` (never commit it, never paste it into
  prompts or CI logs):
  `cd backend && uv run python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`.
  Without it the MFA endpoints answer `503 mfa_not_configured` and nothing else changes.
  **Rotation:** set `MFA_ENCRYPTION_KEY=<new>,<old>` (the first key encrypts, every listed
  key decrypts), restart, then re-enroll or drop the old key once no stored secret needs
  it; dropping a key that still protects a stored secret makes that user's MFA unusable
  (they need a recovery by an operator, who can delete the `user_mfa` row). A malformed
  key stops start-up. `ADMIN_MFA_REQUIRED=true` also requires the key; staging and production
  require both. Windows: a password
  or code check counts for `REAUTH_WINDOW_MINUTES` (default 10) for role grants and
  revokes, account disabling, MFA disabling and recovery-code regeneration.
- `LOG_PSEUDONYM_KEY` (SHOP-082): the HMAC key behind `account_ref` in security-event logs. It and `AI_KEY_SALT` share one strength rule (`app/core/secret_strength.py`): at least 256 bits (64 hex characters or 44 base64 characters), printable ASCII, not repetitive; a weak value stops start-up, in every environment, without echoing it.
  Generate it with `openssl rand -hex 32` into your ignored `.env`; required (32+ characters)
  in staging and production. Unset locally, a random per-process key is used, so references do
  not correlate across restarts. Rotating the key changes all later references only. It is
  separate from every other key.
- Never commit `.env`, paste its contents into issues or prompts, or
  print secrets in logs.
- Defaults are safe: AI uses the mock provider, external sources and
  paid APIs are disabled.

Feature flags (SHOP-016, ADR-0009) are read from `FEATURE_AI_ASSISTANT`, `FEATURE_AI_ASSISTANT_STREAMING` (SHOP-071),
`FEATURE_EXTERNAL_PRODUCT_SOURCES`, `FEATURE_EXTERNAL_LLM` (SHOP-065) and `FEATURE_NOTIFICATIONS`; all default
to `false` and an invalid value stops start-up. Only `ai_assistant` and `ai_assistant_streaming` are
public; read them with
`curl -s http://127.0.0.1:8000/api/v1/config/public-flags`
(`{"ai_assistant":false,"ai_assistant_streaming":false}`). Restart the backend after changing a flag.

Integration settings (SHOP-053, ADR-0003): outbound calls are denied unless
`FEATURE_EXTERNAL_PRODUCT_SOURCES=true`, the provider is in
`INTEGRATION_ENABLED_PROVIDERS` and its exact host is in
`INTEGRATION_ALLOWED_HOSTS`; the SSRF guard also requires https and public
addresses. Timeouts, size cap, redirects and retry bounds are the `HTTP_*`
keys in `.env.example`. `PRODUCT_DATA_ADAPTER` (`mock`, `file`) and
`STORAGE_ADAPTER` (`memory`, `local`) select adapters. The backend test
suite blocks all outbound sockets (`backend/tests/no_network.py`): only the
configured PostgreSQL and Redis endpoints are reachable, loopback needs
`@pytest.mark.loopback`, and `ALLOW_TEST_NETWORK=1` disables the block for
a local debugging session only (never in CI).

Remote image ingestion (SHOP-062, off by default, worker-only): settings
`FEATURE_IMAGE_INGEST`, `IMAGE_INGEST_ALLOWED_HOSTS`, `IMAGE_MAX_BYTES`,
`IMAGE_MAX_PIXELS`, `IMAGE_MAX_DIMENSION` and `IMAGE_PERMITTED_LICENSES` (see
`.env.example`; it needs `STORAGE_ADAPTER=local`). To demo against the local
fixture server (never a real host): run `cd tests && python3 -m fixture_server
--port 8765`; set `FEATURE_IMAGE_INGEST=true`, `STORAGE_ADAPTER=local`,
`FEATURE_EXTERNAL_PRODUCT_SOURCES=true`, `INTEGRATION_ENABLED_PROVIDERS=image_ingest`,
`IMAGE_INGEST_ALLOWED_HOSTS=127.0.0.1`, `INTEGRATION_ALLOW_LOOPBACK_HTTP=true`
and `GATEKEEPER_PROVIDERS={"image_ingest":{"enabled":true}}`; enqueue an
`ingest_image` job (payload `product_id`, `source_url` such as
`http://127.0.0.1:8765/img/jpeg`, `license`, `attribution`, optional `alt_text`)
with `JobQueue.enqueue`. There is no admin endpoint yet. Scenarios under
`/img/`: `png`, `jpeg`, `webp`, `exif-jpeg`, `wrong-magic`, `oversized`,
`oversized-stream`, `bomb`, `redirect-metadata`, `redirect-ok`, `slow`.

Gatekeeper settings (SHOP-054, FR-PLAT-004): `GATEKEEPER_PROVIDERS` is a JSON
object of per-provider policies (`enabled` defaults to false; requests per
minute/hour/day, `max_concurrency`, `cost_per_request_cents`, daily and monthly
`budget_cents_*`, `allowed_operations`, `fallback`). A provider is called only
when its policy is enabled, it is in `INTEGRATION_ENABLED_PROVIDERS` and (for
external providers) the flag of its policy `kind` is on (`FEATURE_EXTERNAL_PRODUCT_SOURCES`
for `product_source`, the default; `FEATURE_EXTERNAL_LLM` for `llm`); otherwise the Gatekeeper
denies with a reason, a retry time and the fallback hint. `AI_TOKENS_PER_REQUEST`,
`AI_TOKENS_PER_SESSION` and `AI_TOKENS_PER_DAY` (ordered, validated at start-up)
bound AI usage for M6; every non-mock provider scope is also capped by
`AI_REAL_PROVIDER_TOKENS_PER_DAY` (default `0` = no real-provider spend, at most
`AI_TOKENS_PER_DAY`) and by `AI_REAL_PROVIDER_CENTS_PER_DAY` (default `0`, estimated spend in
cents on the provider's daily spending counter; `budget_cents_per_day` of the policy can lower it, and
`budget_cents_per_month` caps the shared monthly counter that `check` also charges). Request quotas and
concurrency slots are charged only by `check`, which the adapter calls separately.
Tokens and cents are reserved in one atomic Redis script before a call (`reserve_tokens`, priced with
`LLM_PRICE_INPUT_CENTS_PER_MTOK`/`LLM_PRICE_OUTPUT_CENTS_PER_MTOK`, rounded up) and settled to the
actual usage afterwards; an error or cancellation releases both. The Gatekeeper itself reserves at least
`ceil(estimated tokens x the dearer price)` cents for a real provider (a caller cannot skip the cap by
omitting `cents`) and denies a real provider whose prices are not both set (`spend_price_unknown`). Counters live in Redis under `eshop:gk:`; if Redis is down
outbound and AI calls are denied (fail closed). Callers handle a denial with
`apply_fallback(denied.fallback, {FallbackKind.CACHED: ...})`.

External MCP settings (SHOP-073, default off; guide in [mcp/README.md](mcp/README.md)):
`FEATURE_EXTERNAL_MCP` (false), `MCP_ACCESS_TOKEN` (empty; at least 32 characters when the
feature is on), `MCP_EXTERNAL_CALLS_PER_MINUTE` (60, 1 to 600) and, since SHOP-082, the dedicated
SELECT-only database role `MCP_POSTGRES_USER` (`eshop_mcp_reader`) with `MCP_POSTGRES_PASSWORD`
(no default; the server refuses to start without it). Create the role once per cluster: set
`MCP_POSTGRES_PASSWORD` in `.env` before the first `docker compose up` (the init script creates the
role), or on an existing volume run `sql/mcp_role.sql` and, per database, `sql/mcp_access.sql` as the
superuser, then `alembic downgrade 0022 && alembic upgrade head` to apply the grants (details in
[mcp/README.md](mcp/README.md)). CI creates the role with the same SQL files. The client side
`ESHOP_MCP_CLIENT_TOKEN` is read from the process environment only. Start the server with
`cd backend && uv run python -m app.mcp_server`.

Metrics and traces (SHOP-088, [ARCHITECTURE section 5.2](ARCHITECTURE.md#52-metrics-and-traces-shop-088-adr-0028-implemented);
both off by default):

| Variable | Default | Meaning |
|---|---|---|
| `METRICS_ENABLED` | `false` | Start the internal metrics server in the API and the worker |
| `METRICS_HOST` | `127.0.0.1` | Listening address; `0.0.0.0` only in a container without a published port |
| `METRICS_PORT`, `WORKER_METRICS_PORT` | `9464`, `9465` | Ports of the API and the worker; must differ from each other and from `BACKEND_PORT` |
| `METRICS_SAMPLE_INTERVAL_SECONDS` | `15` | How often the API checks its dependencies for the metrics (1 to 300) |
| `TRACING_ENABLED` | `false` | Send traces to a Collector |
| `TRACING_OTLP_ENDPOINT` | `http://127.0.0.1:4318` | Base URL of the Collector (OTLP over HTTP); `/v1/traces` is added |
| `TRACING_SAMPLE_RATIO` | `0.1` | Share of the requests that are traced (0 to 1) |

With tracing on, start-up refuses `OTEL_*` variables: only the settings above apply.

Try it: `METRICS_ENABLED=true uv run python -m app`, then `curl http://127.0.0.1:9464/metrics`.

Watchdog (SHOP-090, [ARCHITECTURE section 5.3](ARCHITECTURE.md#53-watchdog-shop-090-adr-0028-implemented)), used only by
`python -m app.watchdog`:

| Variable | Default | Meaning |
|---|---|---|
| `WATCHDOG_POSTGRES_USER`, `WATCHDOG_REDIS_USER` | `eshop_watchdog` | Its own accounts; it refuses to start (exit code 2) with those of another process |
| `WATCHDOG_POSTGRES_PASSWORD`, `WATCHDOG_REDIS_PASSWORD` | none | Required; a missing one stops the start |
| `WATCHDOG_API_URL` | `http://127.0.0.1:9464` | Base URL of the API's metrics port; `/ready` is added. The API needs `METRICS_ENABLED=true`, otherwise it is reported as failed |
| `WATCHDOG_PORT` | `9466` | Port for `/metrics`, `/status` and `/health/live`, on `METRICS_HOST`; independent of `METRICS_ENABLED` |
| `WATCHDOG_INTERVAL_SECONDS`, `WATCHDOG_LIMIT_SECONDS` | `15`, `3` | Pause between two rounds; limit of each question |
| `WATCHDOG_ROUNDS_TO_CHANGE` | `3` | Rounds that must agree before a state changes (at least 2) |
| `WATCHDOG_SLOW_SECONDS` | `1` | A slower answer is `degraded` |
| `WATCHDOG_WORKER_SILENT_SECONDS` | `90` | Age from which a beat is stale; a worker writes one every 15 s |
| `WATCHDOG_WORKER_START_SECONDS` | `120` | After its own start the Watchdog calls a missing worker `unknown` for this long, then `failed` |
| `WATCHDOG_QUEUE_WAIT_SECONDS`, `WATCHDOG_QUEUE_DEPTH` | `300`, `100` | Longest wait of a due job; most due jobs |
| `WATCHDOG_RETRYING_JOBS`, `WATCHDOG_NEW_DEAD_LETTERS` | `5`, `1` | Limits for repeated failures and for new dead letters within an hour |
| `WATCHDOG_BUDGET_PERCENT` | `80` | Share of a budget from which it is reported |

The Watchdog needs no secret of the application, also with `APP_ENV=staging` or `production` (its own settings class
leaves out those checks). `ALLOWED_ORIGINS` with `https://` only and `SESSION_COOKIE_SECURE=true` are still checked
there, so give it the same values as the API. Give the worker and the Watchdog the same `SCHEDULE_*`, `GATEKEEPER_*`, `AI_*`, `LLM_PROVIDER` and
`INTEGRATION_ENABLED_PROVIDERS` values: it compares with them. The accounts are created with the first start of
PostgreSQL and with each start of Redis when the passwords are in `.env`. On an existing PostgreSQL volume run
`sql/watchdog_role.sql` once as the superuser and `sql/watchdog_access.sql` for each database as the migration role, which owns them, then
`alembic downgrade 0027 && alembic upgrade head` (this only revokes and grants a few columns). In the local cluster `scripts/cluster.sh secrets` does all of that. An older volume
also lacks two restrictions that the init scripts set for everyone; run as the superuser, the second line in each
application database (also after restoring a backup from before them):

```sql
REVOKE ALL ON DATABASE postgres, template1 FROM PUBLIC;
REVOKE EXECUTE ON FUNCTION lo_creat(integer), lo_create(oid), lo_from_bytea(oid, bytea) FROM PUBLIC;
```

Run one Watchdog at a time: each opens two connections and its role allows three, so during an update with two of them
side by side the new one reports `failed` or `unknown` for lack of a connection. Its chart therefore stops the old one
first (`Recreate`). Try it:
`cd backend && uv run python -m app.watchdog`, then `curl http://127.0.0.1:9466/status`. Compose has no service for it.

AI settings (SHOP-065, ADR-0020; all validated at start-up, defaults are safe): `LLM_PROVIDER`
(`mock` default | `anthropic`), `LLM_MODEL` (exact ID, default `claude-opus-5-5`, no date suffix),
`LLM_API_KEY` (optional secret, never logged), `LLM_EFFORT` (`low` default), `AI_REQUEST_TIMEOUT_SECONDS`
(30), `AI_MAX_OUTPUT_TOKENS` (800, at most `AI_TOKENS_PER_REQUEST`), `AI_MAX_MESSAGE_CHARS` (2000),
`AI_MAX_TOOL_CALLS_PER_TURN` (5), `AI_HISTORY_TURNS` (10) and
`RATE_LIMIT_ASSISTANT_PER_SESSION_PER_HOUR` (30; the `assistant` rule of `RateRules`),
`RATE_LIMIT_ASSISTANT_PER_IP_PER_HOUR` (120), `AI_TOKENS_PER_IP_PER_HOUR` (100000, at least `AI_TOKENS_PER_REQUEST`), `RATE_LIMIT_ASSISTANT_GLOBAL_PER_MINUTE` (600) and, for the
conversation store (SHOP-067), `AI_CONVERSATION_IDLE_TTL_SECONDS` (1800) and
`AI_CONVERSATION_MAX_AGE_SECONDS` (86400, at least the idle value). Hardening (SHOP-082):
`AI_TOKENS_PER_TURN` (unset = three times `AI_TOKENS_PER_REQUEST`; between one and six times it: the most
provider calls a turn can make) caps the tokens of all provider calls of one turn together, reserved atomically
by the Gatekeeper; `AI_KEY_SALT` (secret, at least 32 random bytes) keys every identity-derived assistant key
in Redis with HMAC-SHA256; `AI_PRIVACY_STRICT` (false; a real provider needs it true) refuses a message that
still has personal-data signals after redaction before any model call; `AI_DEGRADED_MAX_CONCURRENCY` (4),
`AI_DEGRADED_RATE_PER_SECOND` (10), `AI_DEGRADED_BURST` (20) and `AI_DEGRADED_PER_IP_PER_MINUTE` (12; per client /64 or IPv4 address and process, `429` above it) bound the keyword fallback per process while
Redis partly fails (excess: a fast `503 assistant_busy`; with Redis fully down the assistant answers `503`,
because sessions need it). Two messages sent at once in one conversation are both kept
(optimistic `WATCH`/`MULTI` merge); if parallel turns keep colliding the later one gets `409 conversation_busy`
and the client sends it again. **`AI_KEY_SALT` is required** when `FEATURE_AI_ASSISTANT=true` outside tests and
always in staging and production (start-up refuses to run without it); with the assistant off in development an
unset value falls back to a random per-process key. Generate a local value into your ignored `.env` (never into
`.env.example`, never into the repository, and do not paste it into a terminal log):
`python3 -c "import secrets; print(secrets.token_urlsafe(48))"`. Compose passes `.env` to the backend and the worker,
so one line `AI_KEY_SALT=<value>` is enough for the dev stack; the e2e and CI stacks generate a throwaway value
at run time (section 10.4). Rotation: replace the value and restart every backend and worker process together; the
budget, rate-limit and stream counters and the conversations keyed by the old value are no longer found (counters
reset, open conversations start over; the shopper sees the "conversation expired" notice), and the old keys expire by
their own TTLs (at most 24 hours). Rotate when the value may have leaked or when someone who knew it leaves; it is
safe at any time because nothing durable depends on it. The assistant endpoint is
`/api/v1/assistant/messages`; with `FEATURE_AI_ASSISTANT=false` it answers with the keyword fallback.
Streaming (SHOP-071): with `FEATURE_AI_ASSISTANT_STREAMING=true` (and the assistant on) the chat uses
`POST /api/v1/assistant/messages/stream` (server-sent events; 404 `streaming_disabled` when the flag is off).
Settings: `AI_STREAM_MAX_SECONDS` (150; 10 to 170 so it stays below the 180 s limit of the frontend proxy and client, at least `AI_REQUEST_TIMEOUT_SECONDS`; below four times the
request timeout a slow turn ends with a `stream_timeout` error event rather than the keyword fallback),
`AI_STREAM_HEARTBEAT_SECONDS` (15; 1 to 60, below the lifetime), `AI_STREAM_PACING_MS` (20; 0 to 1000,
the pause between streamed events) and the concurrent-stream caps `AI_STREAM_MAX_PER_SESSION` (2) and
`AI_STREAM_MAX_PER_IP` (4, at least the session cap); a further stream gets 429 `too_many_streams`. Try it with
`curl -N -H 'Content-Type: application/json' -H "X-CSRF-Token: $T" -b cookies.txt -d '{"message":"a laptop under $1500"}' http://127.0.0.1:8000/api/v1/assistant/messages/stream`
(the token and cookie come from `GET /api/v1/auth/csrf`). The e2e Compose override turns streaming on with a
300 ms pacing so the specs can observe each stage and press Stop.
`LLM_PROVIDER=anthropic` stops start-up unless `FEATURE_EXTERNAL_LLM=true`, a key,
`anthropic` in `INTEGRATION_ENABLED_PROVIDERS`, an enabled
`{"kind":"llm"}` `anthropic` entry in `GATEKEEPER_PROVIDERS` and
`AI_REAL_PROVIDER_TOKENS_PER_DAY > 0`, `AI_REAL_PROVIDER_CENTS_PER_DAY > 0` and both prices `> 0` are all set (the message names what is missing, never the key).
The backend, the worker and `python -m app.mcp_server` refuse to start when any LangSmith/LangChain tracing variable is on or holds a key or endpoint (`LANGSMITH_TRACING`, `LANGCHAIN_TRACING_V2`, `LANGCHAIN_TRACING`, `LANGSMITH_API_KEY`, `LANGCHAIN_API_KEY`, `LANGSMITH_ENDPOINT`, `LANGCHAIN_ENDPOINT`; the message names the variable, never its value); Compose sets both tracing flags to `false`, and tests force them off; no test or default configuration calls a real provider.

Accounts and sessions (SHOP-031) need PostgreSQL (migration `0005`) and Redis.
Try them locally; the session cookie is kept in a cookie jar (`-c`/`-b`):

```bash
J=$(mktemp); B=http://127.0.0.1:8000/api/v1/auth
T=$(curl -s -c $J -b $J $B/csrf | python3 -c 'import json,sys; print(json.load(sys.stdin)["csrf_token"])')
# every POST/PUT/PATCH/DELETE under /api/v1 needs the header X-CSRF-Token: $T (403 csrf_failed otherwise)
curl -s -c $J -b $J -H "X-CSRF-Token: $T" -H 'Content-Type: application/json' \
  -d '{"email":"you@example.com","display_name":"You","password":"a long unique passphrase"}' \
  $B/register                                                # 202, same answer for existing emails
curl -s -c $J -b $J -H "X-CSRF-Token: $T" -H 'Content-Type: application/json' \
  -d '{"email":"you@example.com","password":"a long unique passphrase"}' $B/sign-in
# sign-in rotates the session: fetch a new token with `GET $B/csrf` before further POSTs
curl -s -b $J $B/session                                     # {"authenticated":true,...}
```

There is no email delivery: registration only creates the account. Passwords
need 12 to 128 characters and must not be common (bundled list) or equal to
the email. `SESSION_COOKIE_SECURE` stays `false` for local HTTP development. Sign-in is
limited to 5 failed attempts per minute per account and per client address
(back-off for the address up to 15 minutes), registration to 10 per hour and search to 60 per minute per
address (an IPv6 /64 counts as one address; `RATE_LIMIT_*`); the answer is `429` with `Retry-After`. While you test
locally, clear the counters by restarting Redis (`docker compose restart redis`).

Try the cart (**available now**, SHOP-036) with the same cookie jar: `PUT $API/cart/items/<product_id>`
with `{"quantity": 2}` and the `X-CSRF-Token` header sets a quantity (product IDs are the
`product_id` of `GET /api/v1/products`); `GET $API/cart` shows lines, notices and totals. A guest
cart merges into the customer's cart when you sign in with the same jar. At most
`CART_MAX_QUANTITY_PER_ITEM` (default 10) units of a product fit in a cart.

Try checkout (**available now**, SHOP-037) signed in, with a cart: `POST $API/orders` with the
`X-CSRF-Token` header, an `Idempotency-Key` header (16 to 64 characters, for example
`$(openssl rand -hex 16)`) and a body such as
`{"shipping_address": {"full_name": "Ada", "line1": "1 Main St", "city": "Springfield",
"postal_code": "12345", "country_code": "US"}, "shipping_method": "standard",
"payment_outcome": "approved", "expected_total_cents": <total_cents of the chosen entry in the cart's shipping_options>}`.
Payments are simulated: `payment_outcome` picks `approved`, `declined` or `processing_error`
(no card data is ever sent). Shipping is `SHIPPING_STANDARD_CENTS` (599; free from
`FREE_SHIPPING_THRESHOLD_CENTS`, 5000) or `SHIPPING_EXPRESS_CENTS` (1499); there is no tax.
Repeating the same key and body returns the original order (`200`).

After checkout (**available now**, SHOP-038): `GET $API/orders` lists your orders,
`GET $API/orders/<order_number>` shows one with a tracking timeline (steps after payment are
simulated estimates and never change the status), `POST $API/orders/<order_number>/cancel`
cancels an unshipped order and returns its stock. `GET`/`PATCH $API/me` read and rename the
profile; `GET`/`POST $API/me/addresses` and `PATCH`/`DELETE $API/me/addresses/<id>` manage up to
10 saved addresses, and `POST $API/orders` accepts `"address_id": <id>` instead of an inline
`shipping_address`.

Verify the ignore rules (**available now**):

```bash
git check-ignore -v .env .env.local      # both must be reported as ignored
git check-ignore -v .env.example          # must print nothing (exit code 1)
git ls-files .env.example                 # must list the file
```

## 7. Docker and Docker Compose

| Stage | Services | Milestone |
|---|---|---|
| Basic | `backend`, `frontend` | M1 (SHOP-122) |
| Data | + `postgres` | M2 (SHOP-022) |
| Sessions and limits | + `redis` | M3 (SHOP-030) |
| Jobs | + `worker` (SHOP-052, implemented), `mailpit` mail catcher (SHOP-057, ADR-0019, implemented) | M5 |
| Full stack | Modes (dev, test, e2e, perf), the `mail` profile and the one-command launch `scripts/up.sh` (section 7.3) | M7 (SHOP-076, implemented) |
| Observability | Only in the local kind cluster, not in Docker Compose ([MONITORING](MONITORING.md)) | M8 (SHOP-089, implemented) |

**Basic, data, and sessions and limits stages — implemented (SHOP-122,
SHOP-022, SHOP-030).** `compose.yaml`
(repository root) runs:

- `postgres` (`postgres:18.7-trixie`, pinned by digest in `compose.yaml`, port 5432): data in the named volume
  `postgres-data`. On the first start, `deployment/docker/postgres/initdb/`
  creates the migration and application roles and the databases `eshop`,
  `eshop_test` and `eshop_perf` (section 8). It receives only the database
  values it needs, never the whole `.env`.
- `migrate`: a one-shot container from the backend image that runs
  `alembic upgrade head` as the migration role after PostgreSQL is healthy,
  then exits with code 0. The backend starts only after it succeeded. Two runs at once are safe: the second
  waits up to 120 s for the first. A run waits up to 60 s for PostgreSQL, then fails with one clear line.
- `redis` (`redis:8.12.2-trixie`, pinned by digest in `compose.yaml`, port 6379): sessions and rate-limit
  counters (ADR-0012). `deployment/docker/redis/start-redis.sh` writes an ACL
  file to tmpfs at start-up: the default user is disabled and `REDIS_USER`
  may only use keys under `eshop:`, without administrative or dangerous
  commands. Nothing is persisted (no volume); restarting Redis signs everyone
  out. It runs as the `redis` user with a read-only root file system. The
  backend starts after Redis is healthy; without Redis at run time, catalog
  reads continue and session-dependent requests return 503 (readiness stays
  up, ARCHITECTURE 12.5).

- `backend` (`eshop-ai-backend:local`, port 8000) and `frontend`
  (`eshop-ai-frontend:local`, port 3000). The frontend starts after the backend
  is healthy and reaches it at `http://backend:8000` (`BACKEND_INTERNAL_URL`,
  set at runtime by Compose, never at build time).
- The Dockerfiles and `.dockerignore` files live next to each app
  (`backend/Dockerfile`, `frontend/Dockerfile`; build context is the app
  directory). `deployment/docker/` stays reserved for later stages.
- Health checks are defined in the Dockerfiles (backend `/health/ready`,
  frontend `/healthz`). `docker compose ps` shows `starting`, then `healthy`; the
  frontend waits for a healthy backend, so it may take up to a minute.
- `.env` is required from M2: Compose refuses to start without
  `POSTGRES_PASSWORD`, `POSTGRES_MIGRATION_PASSWORD` and
  `POSTGRES_SUPERUSER_PASSWORD`, and from M3 without `REDIS_PASSWORD`
  (**existing `.env` files need `REDIS_USER` and `REDIS_PASSWORD` added**; see
  `.env.example`). The backend reads `.env`, the frontend never does and
  receives no credentials. The `migrate` container gets only the migration
  role's password, the backend only the application role's and Redis's, and
  `redis` only its own. Compose forces `BACKEND_HOST=0.0.0.0` and `BACKEND_PORT=8000` inside the
  container; override only the published host ports with `BACKEND_PORT` and
  `FRONTEND_PORT` in `.env`.
- Application containers run as non-root with a read-only root file system,
  `/tmp` as tmpfs, all capabilities dropped and `no-new-privileges`.
  PostgreSQL keeps only the capabilities its entrypoint needs to switch to
  the `postgres` user.
- The frontend build downloads fonts (`next/font/google`), so
  `docker compose build` needs network access.
- Images are production-hardened since SHOP-075 (digest-pinned bases, bytecode
  compiled, no package managers, non-root, read-only, distribution security updates
  applied at build time; see section 7.2). Trivy scanning in CI is SHOP-079.
- Image tags: `IMAGE_TAG` (default `local`) selects the tag of both images, for
  example `IMAGE_TAG=m7b docker compose build`, so parallel checkouts and agents
  do not overwrite each other's `eshop-ai-*:local` images.

```bash
docker compose up --build -d   # build and start in the background
docker compose ps              # state and health
docker compose logs -f         # follow logs
docker compose logs backend    # logs of one service (also: frontend)
docker compose down            # stop and remove containers; keeps the database volume
```

Port override (host ports only; the apps still listen on 8000 and 3000
inside the containers):

```bash
BACKEND_PORT=8010 FRONTEND_PORT=3010 docker compose up --build -d
# or put BACKEND_PORT and FRONTEND_PORT in .env
docker inspect --format '{{json .State.Health}}' "$(docker compose ps -q backend)"
```

- All published ports bind to `127.0.0.1`.
- Data lives in named volumes (from M2). `docker compose down -v` **deletes local
  data**; use it only when you intend to reset.
- Native development (without containers) stays supported.

**Worker (SHOP-052).** The `worker` service uses the backend image with
`python -m app.worker`, the application database role only, no published
port, a read-only root file system with `/tmp` as tmpfs for the heartbeat
file, and a healthcheck. It starts after `migrate` finishes and Redis is
healthy. Settings (all in `.env.example`): `JOB_POLL_INTERVAL_SECONDS`,
`JOB_LEASE_SECONDS` (60, at least 15), `JOB_MAX_ATTEMPTS` (5), `JOB_BACKOFF_BASE_SECONDS` (5),
`JOB_BACKOFF_CAP_SECONDS` (900), `JOB_MAX_TOTAL_DURATION_SECONDS`,
`JOB_SCHEDULE_MISSED_WINDOW_SECONDS`, `WORKER_HEARTBEAT_FILE`,
`WORKER_HEALTH_MAX_AGE_SECONDS`, `SCHEDULE_SESSION_CLEANUP_ENABLED` and
`..._INTERVAL_SECONDS`, `SCHEDULE_GUEST_CART_CLEANUP_ENABLED` and
`..._INTERVAL_SECONDS`, `SCHEDULE_IMPORT_FILE_CLEANUP_ENABLED` and `..._INTERVAL_SECONDS`
(staged import files past `IMPORT_STAGED_RETENTION_HOURS`), `GUEST_CART_MAX_AGE_DAYS`. Also new:
`RATE_LIMIT_MEDIA_PER_MINUTE` (600) and `INTEGRATION_LOOPBACK_PORTS` (empty). The cleanup schedules
touch local data only and default to enabled; a schedule that calls an
external source must default to disabled. Stop it with
`docker compose stop worker` (graceful, exits 0). To see all workers, also from another container:
`SELECT worker_id, state, state_since, now() - last_beat_at AS age FROM worker_heartbeats ORDER BY last_beat_at DESC;`
(stored every 15 s; `worker_id` contains the host name).

**Mail catcher and password reset (SHOP-057).** The `mailpit` service (pinned
`axllent/mailpit` image, [ADR-0019](adr/0019-local-mail-catcher.md)) receives
the notification emails and shows them at `http://127.0.0.1:8025` (HTTP API:
`/api/v1/messages`); SMTP is published on `127.0.0.1:1025`. To try the reset
flow: generate a key (`python -c "from cryptography.fernet import Fernet;
print(Fernet.generate_key().decode())"`), then set in `.env`
`FEATURE_NOTIFICATIONS=true`, `MAIL_CATCHER_HOST=mailpit` (use `127.0.0.1` for
a backend started on the host) and `NOTIFICATION_ENCRYPTION_KEY=<key>`, and
restart `backend` and `worker`. Request a reset at `/forgot-password`, open the
message in Mailpit and follow the link. Other settings: `MAIL_CATCHER_PORT`,
`MAIL_FROM_ADDRESS`, `MAIL_TIMEOUT_SECONDS`, `NOTIFICATION_MAX_AGE_SECONDS`,
`APP_PUBLIC_URL`, `PASSWORD_RESET_TTL_MINUTES`,
`PASSWORD_RESET_MIN_RESPONSE_MS` and
`RATE_LIMIT_PASSWORD_RESET_ACCOUNT_PER_HOUR` / `..._IP_PER_HOUR`. Public mail
hosts are refused at start-up. In-app notifications are listed by
`GET /api/v1/me/notifications` (no frontend list yet).

### 7.2 Production images (SHOP-075)

One backend image serves the API (`python -m app`), the one-shot migration
(`alembic upgrade head`) and the worker (`python -m app.worker`): Compose only
changes the command. The frontend is a Next.js `standalone` build.

| Property | Backend (and worker) | Frontend |
|---|---|---|
| Bases (tag and digest) | `python:3.13.18-slim-trixie@sha256:168d3a5d...`, `uv:0.11.10@sha256:bca7f695...` (builder only) | `node:26.13.1-alpine@sha256:6bd9ab43...` |
| Dependencies | `uv sync --locked --no-dev`; bytecode compiled for dependencies and application (hash-based, valid on a read-only file system) | `npm ci` (lockfile-exact); standalone output only |
| Runtime contents | venv, `app/`, `migrations/`, `alembic.ini`; no pip, uv, compilers, tests or dev dependencies | `server.js`, traced `node_modules`, `.next/static`, `public/`, `server/*.cjs`; no npm, yarn, corepack, tests |
| User | `10001:10001` | `node` (1000) |
| Writable paths | `/tmp` (tmpfs) and the media volume (worker only; backend mounts it read-only) | `/tmp` and `/app/.next/cache` (tmpfs) |
| Health check | `python -c urllib...` against `/health/ready`; the worker runs `python -m app.worker_health` (standard library only, about 0.1 s; the same rule as `python -m app.worker --healthcheck`, which imports the whole application and took 5 to 8 s on a loaded machine): the job-loop and the scheduler heartbeat must both be fresh. A job beats for up to one hour, then the worker counts as hung | `node -e fetch(...)` against `/healthz` |
| Shutdown | `STOPSIGNAL SIGTERM`; uvicorn drains for `SHUTDOWN_TIMEOUT_SECONDS` (20), the worker finishes or releases the current job; Compose `init: true` and `stop_grace_period: 30s` | SIGTERM; `stop_grace_period: 15s`. Compose creates no drain file, so a stop can lose requests on kept connections of both servers |

- Compose adds `read_only: true`, `cap_drop: [ALL]` and `no-new-privileges` to every
  application container (PostgreSQL keeps the five capabilities its entrypoint needs).
- No secret is in any layer: configuration and credentials arrive as environment
  variables at run time (`.env`, section 6); the build contexts exclude `.env*`, tests
  and caches (`.dockerignore`).
- **Target architecture:** `linux/arm64` (Apple Silicon, local) and `linux/amd64` (CI and
  cloud). Both bases are multi-arch indexes and the digests pin every platform. Both
  platforms were built for SHOP-075 (arm64 natively, amd64 emulated through Docker Desktop:
  `docker buildx build --platform linux/amd64 ./backend`). Publishing a multi-arch manifest
  is done by `images.yml` on version tags (section 10.3.2, SHOP-080).
- The base stages run `apt-get upgrade` / `apk upgrade` so the image carries the distribution's
  security fixes published after the pinned digest; the pin fixes the starting point, not the
  final package set. Bump the digests regularly (Dependabot) to keep that delta small.
- **Updating a pin:** `docker buildx imagetools inspect <image>:<tag>` prints the index digest;
  change tag and digest together (Dependabot's `docker` ecosystem does this).
- Sizes, build times and the measurement method: `docs/evaluations/images-2026-12.md`.
- Check an image yourself: `docker history --no-trunc <image>`, and
  `docker run --rm --entrypoint sh <image> -c 'id; touch /app/x'` (must fail: read-only).

### 7.3 Compose modes and the one-command launch (SHOP-076)

`scripts/up.sh [MODE] [OPTIONS]` wraps Compose for every local use. It is idempotent, needs only Docker
(Compose v2) and never touches a cloud account.

| Mode | Command | What runs | Compose files | Env file, project |
|---|---|---|---|---|
| `local` (default) | `scripts/up.sh --seed` | The production-like stack from the hardened images (section 7.2): PostgreSQL, Redis, `migrate`, backend, worker, frontend, local image storage (`media-data` volume) and Mailpit | `compose.yaml` | `.env`, `eshop` |
| `dev` | `scripts/up.sh dev` | PostgreSQL, Redis and Mailpit only, for running backend and frontend natively (section 2.2) | `compose.yaml` | `.env`, `eshop` |
| `test` | `scripts/up.sh test` | Integration tests: disposable PostgreSQL (data in tmpfs, `eshop_test` database) and Redis with the CI roles and ACL; no applications | + `deployment/compose/compose.test.yaml` | `.env.test`, `eshop-test` |
| `e2e` | `scripts/up.sh e2e --seed` | The end-to-end stack CI uses (raised limits, notifications and mock assistant on, Mailpit) | + `tests/e2e/compose.e2e.yaml` | `.env.e2e`, `eshop-e2e` |
| `perf` | `scripts/up.sh perf` (no `--seed`: the perf database refuses demo data; load the dataset, section 8.2) | The local performance reference environment PE-1 (PRD 14.1): container limits backend 2 vCPU / 2 GB, worker 1 / 1 GB, PostgreSQL 2 / 2 GB, Redis 0.5 / 512 MB, frontend 1 / 1 GB; no Mailpit; own project, network and PostgreSQL volume; the `eshop_perf` database for migrations, backend and worker | + `deployment/compose/compose.perf.yaml` | `.env.perf`, `eshop-perf` |
| `down` | `scripts/up.sh down [MODE] [--purge]` | Stops the stack of MODE (default `local`); `--purge` also deletes its volumes after you type the project name (or pass `--yes`); it ignores an ambient `COMPOSE_PROJECT_NAME` and refuses project names other than `eshop` or `eshop-<word>` unless `--force-project` | as selected | |

What `local` does, in order: (1) creates the env file **only if it does not exist** (copy of
`.env.example`, random passwords, the notification sealing key and `AI_KEY_SALT` (64 hex characters, 256 bits, required by the assistant) generated locally, mode 600, git-ignored, never printed, never
overwritten; the mock assistant and, with Mailpit, notifications are switched on); (2) `docker compose build`;
(3) `up -d --wait`: PostgreSQL and Redis start, the one-shot `migrate` service applies the migrations, then
backend, worker and frontend start, and the script waits until every service is healthy; (4) with `--seed`
loads the demo catalog (idempotent); (5) prints the URLs and the container status.

Options: `--seed`, `--no-mail` (no Mailpit; notifications stay off), `--no-build`, `--env-file F`,
`--project NAME`, `--init-env-only`. `IMAGE_TAG` selects the image tag. Any `*_PORT`,
`FRONTEND_PROXY_SUBNET` or `FRONTEND_PROXY_IP` value exported before the **first** run is written into the new env
file, which is how a second checkout runs next to the first (`FRONTEND_PORT=3010 BACKEND_PORT=8010 POSTGRES_PORT=5433
REDIS_PORT=6380 MAIL_SMTP_PORT=1026 MAIL_UI_PORT=8026 FRONTEND_PROXY_SUBNET=172.30.0.0/24 FRONTEND_PROXY_IP=172.30.0.10
scripts/up.sh --project eshop2`).

Notes:

- **Profiles.** Mailpit is the optional service: it is in the Compose profile `mail`, so
  `docker compose up` alone starts no mail catcher; `COMPOSE_PROFILES=mail docker compose up -d` (and the script)
  does, and the e2e override keeps it always on. The e2e override also defines the `degraded` profile (SHOP-078), which includes `backend-limited` and `frontend-limited` for the search limit test.
  The `test` overlay puts the application services in an `apps` profile that it never enables.
- **Existing env files.** The script never edits an env file that exists. Add new required secrets by hand, for
  example `AI_KEY_SALT` (needed when `FEATURE_AI_ASSISTANT=true`; `python3 -c "import secrets; print(secrets.token_hex(32))"`).
  An `--env-file` inside the checkout must be git-ignored (`.env`, `.env.<name>`), or the script refuses it.
- **Stale volumes.** PostgreSQL keeps the passwords of its first start. If you delete the env file but not the
  volume, the script stops with a message instead of failing in the migration; restore the file or run
  `scripts/up.sh down --purge`.
- **Integration tests** against the `test` stack (from `backend/`): `set -a; . ../.env.test; set +a;
  POSTGRES_HOST=127.0.0.1 REDIS_HOST=127.0.0.1 REQUIRE_DATABASE_TESTS=1 uv run pytest`.
- **Performance.** `perf` gives SHOP-081 its reference environment; load the dataset into `eshop_perf` as in
  section 8.2 (`POSTGRES_DB=eshop_perf`, `POSTGRES_HOST=127.0.0.1`, the port from `.env.perf`). Verify the limits with
  `docker inspect <container> --format '{{.HostConfig.NanoCpus}} {{.HostConfig.Memory}}'`. Rate limits are the
  defaults; the load test raises them where it needs to.
- **Smoke test** of a running stack: `python3 scripts/smoke_stack.py --base http://127.0.0.1:3000` (localhost only unless `--allow-remote`; health,
  storefront, registration, sign-in, cart, simulated checkout, assistant on the mock provider).
- Manual equivalent of `local`: copy `.env.example` to `.env`, set the four passwords, then
  `COMPOSE_PROFILES=mail docker compose up --build -d --wait` and `docker compose run --rm backend python -m app.seed demo`.

### 7.4 Local Kubernetes cluster (SHOP-085)

One kind cluster with one node ([ADR-0027](adr/0027-local-kubernetes-topology.md)). It runs beside the Compose
stacks and never touches them. The Helm charts (below) run in it. Results: [the cluster](evaluations/cluster-batch-a-2026-12.md)
(Batch A) and [the charts and Secrets](evaluations/cluster-batch-b-2026-12.md) (Batch B).

| Command | What it does |
|---|---|
| `scripts/cluster.sh tools [--install]` | Checks kind, Helm and `kubectl` against `deployment/kubernetes/versions.env`. `--install` downloads kind and Helm from their official releases into `~/.local/bin` after a checksum check |
| `scripts/cluster.sh up` | Creates the cluster (about 30 s). If it exists, starts it when stopped and changes nothing else |
| `scripts/cluster.sh images [COMMIT]` | Builds both images for this computer from the checked-out or the given commit, scans them, loads them and the pinned PostgreSQL, Redis, Mailpit and Argo CD images. An image with a file that its own user cannot read is refused. Nothing is published |
| `scripts/cluster.sh secrets [--rotate GROUP]` | Creates the rules of the API server, the namespace `eshop` and the Secrets of the application (below) |
| `scripts/cluster.sh deploy` | Everything from zero: `up`, `images`, `secrets`, Argo CD and the application as `main` describes it ([GITOPS.md](GITOPS.md)) |
| `scripts/cluster.sh argocd COMMAND` | Argo CD: `install`, `promote`, `check`, `verify`, `sync`, `unblock`, `status`, `proofs`, `ui`, `uninstall` ([GITOPS.md](GITOPS.md)) |
| `scripts/cluster.sh monitoring COMMAND` | Prometheus, Alertmanager and Grafana: `up`, `status`, `ui`, `tracing on`, `tracing off`, `proofs`, `down` ([MONITORING.md](MONITORING.md)) |
| `scripts/cluster.sh rehearse COMMAND` | Breaks things while customers order, then compares orders, payments, stock and mails with what they were told (SHOP-091): `failures` (needs the monitoring), `rollback`, `bad-releases` ([GITOPS section 5](GITOPS.md#5-rollback)) |
| `scripts/cluster.sh status` | Node, pods and memory in use |
| `scripts/cluster.sh proofs` | Installs the charts in a throwaway namespace, checks them and deletes it (about 10 minutes, most of it for 21 backend and 10 frontend replacements under load). `--keep` leaves it running. `--operations` proves rotations, failed updates and recovery instead (about 8 minutes), `--outages` failing migrations, database outages and a stuck worker (about 12 minutes), `--lifecycle` creating and deleting clusters. Refuses while the application is installed (see Before the proofs) |
| `scripts/cluster.sh down [--yes]` | Deletes the cluster and its data after you type its name |

First run, in this order: `tools --install`, `up`, `images`, `proofs`, and `down` when you are done.

- **Before the proofs:** they take the storefront port and cause outages, so nothing may run in the namespace `eshop`.
  Installed with Helm: `helm -n eshop uninstall eshop-app eshop-data`. Installed with Argo CD, which would bring everything
  back: first `scripts/cluster.sh argocd uninstall`, then
  `kubectl -n eshop delete deployment,statefulset,job,service --all`. Both keep the volumes, so the data is there again
  after the next installation. After the second way, install with Argo CD again: Helm refuses the objects that remain.
- **Requirements:** Docker Desktop (Engine 28 or newer) with 8 GB and about 3 GB of free disk space. Other running
  stacks use the same 8 GB. `kubectl` must be version 1.35 to 1.37; if Docker Desktop brings an older one, update it.
- **Isolation:** the script uses its own `.cluster/<name>/kubeconfig` (git-ignored) and never reads or writes
  `~/.kube`. It refuses names other than `eshop` or `eshop-<word>`, and it changes or deletes only a cluster
  that was created from the same checkout. A second worktree needs its own `ESHOP_CLUSTER_NAME` and `ESHOP_CLUSTER_PORT`.
  With another port, `deploy` still takes `publicOrigin` with port 30080 from `values-local.yaml`, so the backend refuses sign-in
  and other changes from the browser: set it there too, in a local commit.
  After an interrupted `up`, run `down`, then `up`. The storefront port (30080) and the Kubernetes API listen on `127.0.0.1` only.
- **Images:** the tag is the commit, so commit changes in `backend/` and `frontend/` first. Any finding
  of the gates stops the load, and so does a scan that doesn't finish. The official PostgreSQL, Redis and Mailpit images are
  the versions Compose uses, pinned by the same digest. They are scanned too, but their findings are only reported,
  because no gate covers them. A Dependabot update of `compose.yaml` therefore also needs the new pin in `versions.env`
  and, for a new tag, in `deployment/helm/eshop-data/values.yaml`; a test fails until they match.
- **Updating a version:** change it in `versions.env` with its checksum or digest, then `down`, `up`, `images`, `proofs`.

**What `APP_ENV=development` changes.** The cluster uses plain HTTP on `127.0.0.1`, which staging and production refuse.
Every other setting they enforce is configured in the cluster as well: `proofs` validates the same settings with
`APP_ENV=staging` and checks that only the first two rows are refused. The other rows follow from them or from `APP_ENV`.

| Point | In the cluster | Staging and production |
|---|---|---|
| Browser origins | `http://127.0.0.1:30080` | HTTPS only |
| Session and MFA cookies | `HttpOnly`, `SameSite`, without `Secure` and without the `__Host-` name prefix | With both |
| HSTS header | Not sent | Sent |
| API documentation | `/api/v1/docs` and the OpenAPI file are served; that one page may load scripts from a CDN | Off |
| Account commands (`app.manage`) | Run without an extra confirmation | Need a confirmation flag |
| Demo data (`app.seed`) | Allowed | Allowed in staging, refused in production |
| Local MCP server | Could be started by hand; it isn't part of the cluster | Refused |

Unchanged: sign-in and permissions, required two-factor sign-in for staff, CSRF and `Origin` checks, rate limits, the
trusted-proxy rule, log pseudonyms, and one Secret per component.

#### Helm charts (SHOP-086)

> Run in the local cluster on 2026-12-28: 265 of 265 checks passed in the last run of each part (charts, operations, clusters and outages), not all from the same commit ([results, earlier failures and open points](evaluations/cluster-batch-b-2026-12.md)).

Two charts in `deployment/helm/`, both in the namespace `eshop`. `eshop-data` holds PostgreSQL, Redis, Mailpit and
the network rules that lead to them; `eshop-app` holds the migration, backend, worker, frontend and the volume for
product images. `eshop-data` comes first, because the migration needs a database and its network rule.

```bash
export KUBECONFIG=.cluster/eshop/kubeconfig
scripts/cluster.sh secrets
helm upgrade --install eshop-data deployment/helm/eshop-data --namespace eshop --wait
helm upgrade --install eshop-app deployment/helm/eshop-app --namespace eshop --wait --timeout 15m \
  --values deployment/helm/eshop-app/values-local.yaml --set-string image.tag="$(cat .cluster/eshop/image-tag)"
kubectl --namespace eshop exec deployment/backend -- python -m app.seed demo   # demo products
kubectl --namespace eshop port-forward deployment/mailpit 8025   # mail: http://127.0.0.1:8025
```

- **Values:** `values-local.yaml` holds everything that belongs to the kind cluster. `values.yaml` has no usable default
  for the image, the public address and the pod range, and `values.schema.json` refuses unknown names, tags that are not
  a commit, public or Service addresses as the pod range, other database images, missing limits and requests above them.
  Staging and production also need HTTPS and refuse the mock assistant and the mail catcher. Replicas, users, probes and
  security settings are fixed in the templates.
- **Images** are never pulled: they must be on the node. Another registry needs images pinned by digest first.
- **Settings** are written into the pods, not into a shared ConfigMap. If an update fails, an old pod that restarts
  still gets the settings of its own version. Secrets are the exception: every version reads the current ones.
- **Failed update:** if the migration fails, nothing else changes and the worker keeps running. If the migration succeeds
  but the new pods don't start, storefront and backend keep running on the old version, and **the worker is down**: its
  old pod stops before the new one starts. Mail and other jobs wait in the database; nothing is lost. What to do:
  1. `kubectl -n eshop get pods` shows which pod doesn't start, `kubectl -n eshop describe pod <name>` and
     `kubectl -n eshop logs <name>` show why.
  2. Go back at once: the install command above with the last good tag (`helm -n eshop history eshop-app` and
     `helm -n eshop get values eshop-app --revision <n>` show it). Look for the mistake afterwards.
  3. `kubectl -n eshop rollout status deployment/worker` confirms that the worker runs again.

  With `--rollback-on-failure` in the install command Helm does step 2 itself when `--timeout` ends. It then also removes
  the failed pods and their logs, so the flag suits an update that nobody watches. Until then the worker is down either way.
- **Helm was killed during an update** (for example the terminal was closed): the next command stops with "another
  operation (install/upgrade/rollback) is in progress". `helm -n eshop rollback eshop-app --wait` goes back to the last good
  revision and clears that; then repeat the update. Ctrl+C needs no repair, because Helm marks the update as failed itself.
- **Requests during an update:** the old backend and the old frontend serve for 6 s more, and each of their answers then ends
  its connection, so that none breaks off when they stop (`preStop`; in 31 replacements under load nothing was lost). An
  answer that began before that keeps its connection, so a small gap remains.
  Of the 30 s that the frontend gets, 24 s then remain: a longer assistant answer is cut off. As a second line, the frontend repeats a GET or HEAD once when a connection breaks.
  A POST is not repeated, because it could take effect twice. In that short moment it can answer 502: look whether the change
  arrived before you send it again. If a page arrives without a part of its content, reload it.
- **Migration:** a Job runs before every install and upgrade, at most 10 minutes (two attempts, which may each wait
  3 minutes). Give Helm more time than that. If it fails, the old version keeps running, and
  `kubectl -n eshop logs job/migrate` shows why.
- **Rollback:** nothing undoes a migration. Install the older tag with the command above: its migration finds a database
  that is newer than the image, changes nothing, logs both revisions and succeeds (`MIGRATION_ALLOW_NEWER_DATABASE`).
  `helm rollback` skips the migration. Either way the older image must be able to work with the newer database.
- **Removing:** `helm uninstall` keeps the database and product image volumes. It also leaves the finished `migrate` Job,
  because Helm doesn't manage hooks after they ran: `kubectl -n eshop delete job migrate`. The next install replaces it
  anyway. `scripts/cluster.sh down` deletes everything.
- **Interrupted first start of PostgreSQL:** if its pod stops while it creates the database, the volume is only half
  prepared, and the next start skips the rest. The migration then reports that PostgreSQL refused the role. Only when the
  database has never been used, delete the volume and start again:
  `kubectl -n eshop scale statefulset/postgres --replicas=0`, `kubectl -n eshop delete pvc data-postgres-0`, then the
  same `scale` command with `--replicas=1`.
- **Checks:** `scripts/check_charts.sh --only charts` needs the pinned Helm and Docker and takes about 40 s. Without `--only` the
  script also runs the parts `argocd` and `monitoring` (together about 8 minutes); CI runs the three in parallel jobs. It lints,
  renders, validates against the pinned Kubernetes version (kubeconform), applies the project's rules
  (`scripts/chart_checks/`, tests in `tests/charts/`) and scans the result with Trivy. Every rule has a test that breaks
  the chart and expects a refusal.
  The schemas come from GitHub: only when nothing but their download fails, the validation is repeated, at most twice
  (`scripts/kubeconform.sh`).
- **Picture of the cluster:** `tests/charts/pictures/` holds everything both charts render, with `@COMMIT@` as the image tag,
  and `eshop-app-tracing.yaml` the application with traces on. Any
  difference fails with a diff, so a pull request shows each change of the cluster's content. After an intended change run
  `scripts/check_charts.sh --update-pictures` and commit the result. Updating it doesn't satisfy the rules, which say what is wrong.
- **Adding a workload or another object:** one template file, one entry per connection in the list of the chart it leads to, its
  Secret in `scripts/cluster_secrets.py`, and its approval in `scripts/chart_checks/`: the object in `inventory.py`, its user, image
  and command in `rules.py`, its settings, probes, Services and network rules in the files of that name. Everything that isn't
  listed there is refused, also a second object with the label of an approved one. Templates may contain only simple insertions and
  the actions listed word for word in `sources.py`; a new condition also needs a test that renders both sides.

#### Secrets of the cluster (SHOP-092)

`scripts/cluster.sh secrets` creates random values, one Secret per workload. It never shows a value and keeps existing
ones, so it can be repeated. A lost Secret gets shared values back from the others. If the database exists and a password
or an MFA or notification key is lost everywhere, the script changes nothing and names the command that sets new ones. The exception is the
Watchdog's password: in a running database each call also creates or repairs that one account, because a database from before the Watchdog has none
([GITOPS section 5](GITOPS.md#5-rollback)). It sets the password, attributes, connection limit, settings (all others are removed) and expiry (none), and grants the few
columns it reads. If the account is a member of another role (or the other way round), owns something or has any further right, the script names that and changes
nothing: somebody did it by hand and has to take it back. One gap: in `eshop_test` and `eshop_perf` it accepts any right on the schema `public`, `CREATE` included.

| Secret | Holds |
|---|---|
| `postgres-secrets` | Superuser, application, migration and Watchdog password (to create the roles) |
| `redis-secrets` | Redis passwords of the application and of the Watchdog |
| `migrate-secrets` | Migration password; no other application workload has it |
| `backend-secrets` | Application and Redis password, keys for log pseudonyms, notifications, MFA and the assistant |
| `worker-secrets` | Application and Redis password, keys for log pseudonyms and notifications |
| `watchdog-secrets` | The Watchdog's own passwords: in PostgreSQL it reads a few columns, in Redis it may only `PING` |

The frontend and Mailpit have none. Rotation, which restarts the workloads that use the values:

| Command | Effect |
|---|---|
| `secrets --rotate postgres` | New passwords in the database first, then in the Secrets. Also repairs lost or different passwords |
| `secrets --rotate redis` | Redis restarts, so everybody is signed out and limits start again |
| `secrets --rotate keys` | New keys. The worker restarts first and must be ready before the backend gets them, so it can open every mail that the backend seals. Old MFA and notification keys stay behind the new one, so existing data remains readable. Log references and assistant conversations start again |
| `secrets --rotate all` | All of the above, for when all Secrets are lost |

**Short interruption, expected:** PostgreSQL knows only one password per role. From the moment it changes until the new backend
pod runs, the old one cannot open new database connections. With 8 visitors, 2 of 547 to 38 of 275 requests failed in that time (three runs)
(503, or a page without a part of its content). The proof measures this and doesn't judge it. Rotate when few people use the shop. With
`redis` and `all`, everything that needs a session (sign-in, cart) answers 503 for about 10 seconds, the last 6 of them after
the script has finished. `keys` interrupted nothing.

**Lost MFA key:** `backend-secrets` is the only place that holds it. After `--rotate keys` the stored MFA secrets cannot be
read, so staff cannot sign in with them (503). Start with an empty cluster,
or create a new account with another email. The command asks for the password without showing it:

```bash
kubectl -n eshop exec -it deployment/backend -- \
  python -m app.manage create-admin --email new-admin@example.com --display-name "New admin"
```

If the notification key is lost too, unsent mail stays unreadable.

If a rotation stops halfway, run it again. Until then the plain command changes nothing and names the one to repeat, also when
all Secrets are new already but a workload still runs with the old values (it leaves a ConfigMap `unfinished-rotation-<group>`). Values that were exposed: recreate the cluster (`down`, `up`), which also
drops the old MFA and notification keys.

### 7.1 Planned Local Ports (Approved in SHOP-006)

| Service | Port | Milestone |
|---|---|---|
| Frontend (Next.js) | 3000 | M1 |
| Backend API (FastAPI) | 8000 | M1 |
| PostgreSQL | 5432 | M2 |
| Redis | 6379 | M3 |
| Mail catcher web UI and API (Mailpit) | 8025 (SMTP 1025), bound to 127.0.0.1 | M5 (ADV, SHOP-057) |
| Grafana, Prometheus, Alertmanager, Jaeger (`scripts/cluster.sh monitoring ui`, only while it runs) | 3001, 9090, 9093, 16686, bound to 127.0.0.1 | M8 (SHOP-089) |
| OpenTelemetry Collector (OTLP gRPC / HTTP) | 4317 / 4318, only inside the cluster | M8 (SHOP-089) |
| Metrics of the API / the worker | 9464 / 9465, bound to 127.0.0.1, off by default | M8 (SHOP-088) |
| Argo CD web page (`scripts/cluster.sh argocd ui`, only while it runs) | 8080, bound to 127.0.0.1 | M8 (SHOP-087) |
| Watchdog: metrics, status, liveness | 9466, bound to 127.0.0.1 | M8 (SHOP-090) |
| Storefront in the local Kubernetes cluster | 30080, bound to 127.0.0.1 | M8 (SHOP-085) |

If a port is in use, override it in `.env`; never change the defaults in
committed files for personal convenience.

## 8. Database Migrations and Seed Data

**Available from M2** (SHOP-022, SHOP-023; conventions in
[ADR-0011](adr/0011-postgresql-search-and-data-access.md)).

| Database | Purpose | Used by |
|---|---|---|
| `eshop` (`POSTGRES_DB`) | Development data and demo dataset | Backend, `alembic`, seeder |
| `eshop_test` | Automated integration tests; rebuilt from base by the tests | `pytest` |
| `eshop_perf` | Performance dataset only (SHOP-028) | Performance generator and measurements |

| Role | Privileges | Used by |
|---|---|---|
| `eshop_migrator` (`POSTGRES_MIGRATION_USER`) | Owns the databases and the `public` schema (DDL, trusted extensions) | Alembic, test set-up |
| `eshop_app` (`POSTGRES_USER`) | `SELECT`, `INSERT`, `UPDATE`, `DELETE` on tables only | The running backend |
| `postgres` (`POSTGRES_SUPERUSER_PASSWORD`) | Superuser of the local container only | Container initialization |

- Roles and databases are created once, when the volume is first
  initialized. If you change a password in `.env` afterwards, either run
  `ALTER ROLE` as `postgres` or recreate the volume (which deletes local data).
- Schema changes are made only through Alembic migrations
  (`backend/migrations/versions/`, numbered revision IDs such as `0002`);
  never edit an applied migration. New revision:
  `uv run alembic revision -m "short description" --rev-id 0003` (`backend/`).
- Migrations follow expand/contract so the previous release keeps working. They run in one transaction under
  a lock, so do not use `autocommit_block` or `CREATE INDEX CONCURRENTLY` (ARCHITECTURE 7).
- An older image normally refuses a database that a newer release has migrated ("Can't locate revision").
  For a rollback set `MIGRATION_ALLOW_NEWER_DATABASE=true` (default `false`): `alembic upgrade head` then
  changes nothing, logs one warning with the unknown revision and ends with success. This is safe because of
  expand/contract (FR-DEV-018). It covers only `upgrade head` and a single unknown revision with a higher number
  than the image's own head; an empty version table, several heads, other IDs and other commands still fail.
- If every run ends with "Another migration run did not finish", look for the holder of the lock. It is
  usually a run that still works, or one whose process was killed while a long statement goes on in the server, so check `state` and `xact_start` first. As the superuser, in the
  application database (`docker compose exec postgres psql -U postgres -d eshop`):

  ```sql
  SELECT a.pid, a.usename, a.client_addr, a.state, a.xact_start, left(a.query, 80) AS query
  FROM pg_locks l JOIN pg_stat_activity a USING (pid)
  WHERE l.locktype = 'advisory' AND l.granted AND a.datname = current_database()
    AND (l.classid::bigint << 32 | l.objid::bigint) = x'6553686F704D4947'::bigint;
  SELECT pg_terminate_backend(<pid>);  -- rolls that run back completely and frees the lock
  ```
- The application connects with a 5-second statement timeout
  (`DATABASE_STATEMENT_TIMEOUT_MS`); readiness (`/health/ready`) returns 503
  while PostgreSQL is unreachable, liveness stays 200. Readiness answers within about a second even when
  PostgreSQL or Redis is silent (limit 0.8 s for all checks together). Requests to a silent PostgreSQL get a
  503 after at most the statement timeout plus 1 s. Keep that sum and `DATABASE_CONNECT_TIMEOUT_SECONDS`
  clearly below the 10 s of the frontend proxy (ARCHITECTURE 12.5).
- Integration tests (`backend/tests/integration/`) run against `eshop_test`
  using the credentials from `.env`, rebuild it with downgrade and upgrade,
  and refuse any database whose name does not end in `_test`. Without a
  reachable database they are skipped locally; CI sets
  `REQUIRE_DATABASE_TESTS=1` so they fail instead. CI verifies upgrade,
  downgrade and upgrade again, and that the models match the migrations.
  Further migration tests prove that rows written before `0022` survive the
  upgrade with their defaults and constraints and that a second
  `upgrade head` changes nothing (SHOP-077).
- Outage tests (`tests/integration/test_database_outage.py`) use a real
  refused PostgreSQL connection, and a stoppable TCP forwarder to show that
  requests and readiness recover without restarting the app. Redis outages in
  integration tests use the shared `redis_down` fixture
  (`tests/integration/conftest.py`). Tests wait out TTLs through
  `tests/integration/clock_support.py` (Redis expiry and slot deadlines moved
  forward) or events and bounded polling, not fixed sleeps.
- The demo seeder is deterministic (fixed seed) and creates synthetic
  data only; it is safe to re-run on a local database (SHOP-025).
- Dropping or resetting a shared or cloud database is a destructive
  operation and requires explicit owner approval.

### 8.0 Back-office accounts and roles (SHOP-040)

There are no default administrator credentials. Create the first administrator
on a migrated database (from `backend/`, as the application role):

```bash
uv run python -m app.manage create-admin --email admin@example.com --display-name "Admin"
uv run python -m app.manage grant-role --email someone@example.com --role administrator
```

- The command asks for the password twice without showing it. There is no `--password` option, so the
  password isn't in the process list. Scripts can set `ESHOP_ADMIN_PASSWORD` instead. Don't type
  `ESHOP_ADMIN_PASSWORD='...'` in front of the command: that line stays in your shell history. The password policy applies and an existing email is refused.
- Both commands write an audit entry with the actor `system:cli`; `grant-role` also ends
  the account's sessions. Exit codes: 0 success, 1 refused, 2 invalid input.
- With `APP_ENV=staging` or `production` they refuse to run unless you add
  `--confirm-shared-environment`.
- Back-office users sign in through the normal sign-in; their sessions use the stricter
  `ADMIN_SESSION_*` limits and they cannot use the cart or checkout. Further roles are
  managed through `PUT` and `DELETE /api/v1/admin/users/{id}/roles/{role}` or, in the
  browser, the admin UI at `/admin/roles` (audit history at `/admin/audit`).

### 8.0.1 Inventory administration (SHOP-043)

`/api/v1/admin/inventory` needs no new setting or environment variable. Its limits are
constants of the inventory module (`app/modules/inventory/domain.py`): adjustment 100 000
units, stock level 1 000 000, low-stock threshold 10 000, note 500 characters. Concurrency
tests (`tests/integration/test_inventory_admin_concurrency.py`) need the PostgreSQL and Redis
test services like the other integration tests.

### 8.1 Demo dataset (SHOP-025, SHOP-063)

- Content: 8 top-level categories with nested subcategories (45 in total, up
  to three levels) and their attribute schemas, and **546 products (530 active,
  9 draft, 7 archived)**: the 60 hand-written products of `demo/products.json`
  (`demo-0001` to `demo-0060`, 164 reviews) plus 486 generated ones
  (`demo-0061` and up, 18 per category in each of the 27 product categories,
  so every top-level category has at least 40 active products and every
  subcategory with products is covered). Every product has typed
  specifications that pass its category schema, integer-cent prices (about a
  third also carry a higher list price), stock covering all availability
  categories (about 8% out of stock, 12% low stock; cheap products are the
  heavily stocked ones), and 0 to 4 synthetic reviews (1,219 in total, all
  flagged `is_demo`). Data files: `backend/app/modules/catalog/demo/` (the
  hand-written part); generator: `backend/app/modules/catalog/demo_gen/`.
- The generator is deterministic: a fixed seed (`demo_gen.SEED`), fixed profiles
  (`profiles*.py`) and no clock, so seeding twice yields identical data
  (AC-027). Changing a profile or the seed renumbers later products; the seeder
  restores edited rows and archives products that left the dataset. Model names
  are invented words, brands are the existing fictional brands, GTINs are
  EAN-13 codes in the restricted-circulation prefix 29 with valid check digits
  (hand-written products have none), and MPNs and SKUs are unique.
- Images are the existing self-authored placeholders; nothing is fetched. The
  dataset can be exported to the import CSV/JSON format (one file per
  top-level category stays under the 50-column limit) and passes the import
  dry run with zero errors (`tests/integration/test_demo_dataset_import.py`).
- Seeding takes about 3 seconds locally (546 products, one transaction; about
  10 seconds including the start of a `docker compose run` container).
- Command (after `uv run alembic upgrade head`): `uv run python -m app.seed demo`
  from `backend/`, or `docker compose run --rm backend python -m app.seed demo`.
  It runs as the application role and logs a summary.
- Idempotent and deterministic: rows are upserted by natural keys in one
  transaction, so re-running changes nothing; edited demo rows are restored and
  demo products removed from the dataset are archived, never deleted.
- The command refuses to run when `APP_ENV=production` or when the database
  name ends with `_perf`.
- Brands are fictional and all text is synthetic; never load real customer
  data. Placeholder images (`frontend/public/demo/placeholders/<category>.svg`)
  are self-authored and licensed CC0-1.0.

### 8.1.0 Price synchronization (SHOP-059)

Back-office route `/admin/price-sync` (`imports.read` to view, `imports.write` to run and decide).
The `price_sync` job reprices **active** products (by default) from a **seeded price simulator** (simulated prices,
never market data; no network call). Small changes apply at once and write one `price_history` row
(source `simulator`, simulated); changes above the threshold are held as pending approvals until a
Catalog Manager or Administrator approves or rejects them. Settings (all in `.env.example`):
`SCHEDULE_PRICE_SYNC_ENABLED` (default `false`), `SCHEDULE_PRICE_SYNC_INTERVAL_SECONDS` (3600),
`PRICE_SYNC_THRESHOLD_PERCENT` (30; a change of exactly this share applies), `PRICE_SYNC_SOURCES`
(comma-separated product sources to reprice; empty = all sources), `PRICE_SYNC_PRODUCT_STATUSES` (default `active`;
add `draft` explicitly to reprice drafts too; `archived` is refused at start-up because a retired product is never
repriced; applies to scheduled and manual runs), `PRICE_SIMULATOR_SEED`
(same seed and slot give the same prices), `PRICE_SYNC_MANUAL_WINDOW_SECONDS` (300).

Run it: start the stack with the worker, sign in as a Catalog Manager or Administrator, open
`/admin/price-sync` and choose **Run sync now** (requests inside one window share one run), or set
`SCHEDULE_PRICE_SYNC_ENABLED=true` on the worker. The simulator moves each product by at most 5%,
and makes at least one large move (31 to 50%) per slot so held changes can be demonstrated.
Without a worker the request stays `queued`. The end-to-end stack limits the sync to the source
`e2e-price-sync` and sets `PRICE_SYNC_PRODUCT_STATUSES=draft,active` (`tests/e2e/compose.e2e.yaml`), because the
specs' import creates draft products; the demo catalog keeps its prices.

### 8.1.1 Product import (SHOP-055)

Back-office route `/admin/imports` (permissions `imports.read`, `imports.write`: Catalog Manager
and Administrator). Flow: upload and **check** the file (dry run: nothing is written to the
catalog), then **confirm**; a worker (`python -m app.worker`, the `worker` Compose service)
runs the `import_products` job. Without a running worker a confirmed import stays `queued`.

**File formats.** CSV (UTF-8, header row, comma separated, RFC 4180 quoting) or JSON (an array of
flat objects, or `{"products": [...]}`), at most 10 MB (`IMPORT_MAX_UPLOAD_BYTES`), 100,000 rows, 50
columns. Row numbers in reports: CSV spreadsheet row (header = 1), JSON array index (from 1);
row 0 is the file itself. Samples: `backend/tests/fixtures/product_data/products.csv`, `products.json`.

| Column | Required | Type and rules |
|---|---|---|
| `external_id` | yes | text up to 100 characters; with the source it identifies the product (upsert key) |
| `name` | yes | text up to 300 characters |
| `brand` | yes | text up to 100 characters containing a letter or digit (its lowercase letters and digits, hyphenated, at most 80 characters, identify it); created when new |
| `category` | yes | category slug, or a unique category name; must exist and not be archived |
| `price_cents` | yes | whole number of USD cents, 0 to 100,000,000 (`12.50` is rejected) |
| `description` | no | text up to 5,000 characters; empty keeps the existing text |
| `sku` | no | uppercase letters, digits, hyphens (up to 40); derived as `<SOURCE>-<EXTERNAL-ID>` when absent |
| `gtin` | no | 8, 12, 13 or 14 digits with a valid check digit (GTIN-8, UPC-A, EAN-13, GTIN-14); compared as GTIN-14, so leading zeros do not make another code; the stored form is kept |
| `mpn` | no | manufacturer part number, up to 100 characters |
| `status` | no | `draft` (default) or `active`; applies to new products. `active` needs an image and all required specifications |
| `image_url`, `image_license`, `image_attribution`, `image_alt` | no | an `/demo/...` asset path or an https URL whose host is in `CATALOG_IMAGE_HOSTS`; licence and attribution are required with a URL; never fetched |
| `spec.<key>` | per category | one column per specification attribute of the category, e.g. `spec.ram_gb`; types come from the attribute schema (numbers, `true/false/yes/no/1/0`, text) |

Unknown columns are ignored (listed in the dry run). Optional columns that are absent or empty never
clear existing values; `spec.*` values are set key by key. Updates never change SKU, slug or status.
Text in a used column or `spec.*` column name that the database cannot store (NUL, unpaired
surrogate, both possible only in JSON) makes the row invalid.
`source` (query/field, default `file-import`) names the origin: products are matched on `(source,
external_id)`; `admin`, `demo` and `perf` are reserved.

**Known limit.** The check compares every new row with all products of the same brand and category from other sources. With 5,000 such
rows and 5,000 such products it takes more than 47 s, and the storefront gives up after 10 s with HTTP 502 (measured on 2026-12-29).
Until that is repaired, split such a file into small ones (not measured). A file with a new brand is not affected: 5,000 rows took 0.4 s.

**Row verdict.** The dry run and the job apply the same rules to the rows in file order, and a key
that one row releases or takes (GTIN, brand + MPN) counts for the later rows, whatever the batch size:

1. a repeat of an earlier row of the file (external ID, GTIN, brand + MPN) is a duplicate;
2. the same GTIN, then the same brand + MPN (including the MPN a product keeps when the row changes
   its brand), as another product is a duplicate: skipped and reported, never merged;
3. a new product whose SKU or address is taken fails;
4. a row that changes the price of an archived product fails; other changes to it still apply;
5. otherwise the product is updated (no change = `skipped`, last-synced time refreshed) or created
   with a zero-stock row.

An applied price change, whatever its size (the price sync threshold does not apply to imports),
writes one `price_history` row (old, new, source, `simulated` false, the database's time of writing)
and clears a list price below the new price; creation and an unchanged price write none. The job
judges each row against the catalog as it is when the job runs, so edits, syncs or imports made
after the dry run change its counts and errors accordingly. Counts: created, updated, skipped
(unchanged and duplicates), failed (invalid and refused rows). Job states: `queued`, `running`,
`succeeded`, `partially_succeeded` (some rows failed), `failed` (nothing could be imported). A retry
(`POST /admin/imports/{id}/retry`, only from `failed` or `partially_succeeded`, once per import)
creates a new linked import that reads the same stored file again; unchanged rows are skipped.

**Probable duplicates and record retry (SHOP-061).** After the exact rules above, a row that would
create a new product is compared by normalised title (lower case, punctuation folded; PostgreSQL
`pg_trgm` `similarity()`) with the existing products of the same brand and category that came from
another source. A best match at or above `IMPORT_FUZZY_THRESHOLD` (0.8; range 0.3 to 1) is **held**:
counted as skipped, never imported or merged, and listed in the review queue of the import
(`/admin/imports/{id}`, section "Probable duplicates", side by side with the existing product). The
dry run reports these rows without writing. A person with `imports.write` decides: "Not a duplicate"
releases the row, "Duplicate" keeps it skipped (changeable until a retry took the row over). **Retry
failed records** (`POST /admin/imports/{id}/retry-records`) creates a new linked import that processes
only the failed rows (on the first record retry of that import) and the released rows, never the rows
that succeeded; 409 when nothing is left. Brands that do not exist yet and products of the same source
are not compared. Limitations: one best match per row; a whole-file retry
(`/retry`) evaluates the rows again and does not remember earlier decisions.
Jobs and price history (SHOP-056): `/admin/jobs` lists every background job (filters: status, type,
UTC dates), `/admin/jobs/dead-letter` the jobs that failed for good, `/admin/jobs/{id}` shows the attempts,
the redacted payload and error, and offers Retry (a new job linked by `retry_of`; the original stays in the
history) and Discard (leaves the dead-letter queue, record kept) to holders of `jobs.write`; both ask for
confirmation and write one audit entry. `/admin/price-history` lists price changes (old and new price, source,
a "Simulated" label for simulator prices) with a per-product filter. A deterministic failed job for local
checks: import a CSV whose rows name a category that does not exist (the dry run accepts it, the worker fails it
permanently). The Playwright specs `admin-jobs` and `admin-price-history` use exactly that.

```bash
# upload through the API (session cookie and CSRF token as for any admin write)
curl -b cookies -H "X-CSRF-Token: $T" -H "Content-Type: text/csv" --data-binary @products.csv \
  "http://127.0.0.1:8000/api/v1/admin/imports/dry-runs?filename=products.csv&source=file-import"
cd backend && uv run pytest tests/integration/test_imports_perf.py -s   # AC-026 throughput measurement
```

Settings (`.env.example`): `IMPORT_MAX_UPLOAD_BYTES` (10485760), `IMPORT_BATCH_SIZE` (100, rows per
transaction), `IMPORT_REPORT_MAX_ROWS` (1000 problems listed per dry run; counts are complete),
`IMPORT_STAGED_RETENTION_HOURS` (24) and `IMPORT_STAGED_MAX_PER_USER` (10) for unconfirmed uploads,
`IMPORT_FUZZY_THRESHOLD` (0.8, title similarity from which a new product is held for review).
Measured throughput on a developer laptop (local PostgreSQL): 10,000 records in about 22 s
(about 27,000 records per minute; AC-026 asks for 1,000); the PE-1 figure (container limits, end to end) is a median of 18,696 records per minute, see `docs/evaluations/performance-baseline-2026-12.md`.

### 8.1.2 Local fixture product source (SHOP-058)

External product sources are off by default and no real provider exists. To try the adapter
machinery locally, run the loopback fixture server and set the environment variables listed in
[docs/integrations/fixture-source.md](integrations/fixture-source.md):

```bash
cd tests && python3 -m fixture_server --port 8765   # 127.0.0.1 only; Ctrl+C to stop
```

New settings (all in `.env.example`): `INTEGRATION_ALLOW_LOOPBACK_HTTP` (default `false`),
`EXTERNAL_SOURCE_FIXTURE_BASE_URL`, `EXTERNAL_SOURCE_CACHE_TTL_SECONDS` (300; `0` disables the
cache), `EXTERNAL_SOURCE_MAX_RESPONSE_BYTES` (1 MiB), `EXTERNAL_SOURCE_MAX_PAGES` (20). Tests:
`uv run pytest tests/integrations -k external_source` (recorded fixtures, no sockets) and the
`loopback`-marked tests that start the server on a random local port.

### 8.2 Performance dataset (SHOP-028)

A deterministic synthetic dataset (FR-IMP-024, AC-028) for performance
measurements: 10,000 products across eight top-level categories (with
specifications, synthetic reviews, images and stock in all three availability
categories), 500 customers and 5,000 orders. It is generated from a fixed seed
(default `20261201`, version `perf-v1`); the same seed gives byte-identical
output. (SHOP-126 changed the display text of yes/no specifications, so the checksum of
`products.jsonl` differs from earlier runs; the values and the workload are the same.) The tooling
lives in `backend/perf/` (outside `app`, so it never ships
in the backend image) and runs from `backend/`:

```bash
# 1. Create the schema in the dedicated database (migration role; once)
POSTGRES_DB=eshop_perf uv run alembic upgrade head
# 2. Write the dataset files (default directory .perf-data/, git-ignored)
uv run python -m perf generate --output .perf-data
# 3. Load products into the performance database (replaces its previous data)
POSTGRES_DB=eshop_perf uv run python -m perf load
# 4. Refresh planner statistics (the table owner, i.e. the migration role)
docker compose exec postgres psql -U eshop_migrator -d eshop_perf -c ANALYZE
# 5. Benchmark catalog queries (JSON to stdout, or --output result.json)
POSTGRES_DB=eshop_perf uv run python -m perf benchmark --output result.json
```

- **Guard:** `load` and `benchmark` refuse to run (exit 1, logged reason, no
  writes) unless `POSTGRES_DB` ends in `_perf`, `POSTGRES_HOST` is the
  local Compose database and `APP_ENV` is `development` or `test`. `load` deletes all catalog and inventory rows of that database
  first, so it never touches `eshop` or `eshop_test`. It is never run at
  application start-up.
- Run step 4 before measuring: right after a reload the planner has no
  statistics for the new rows, and the first measurements can be several
  times slower until autovacuum analyzes the tables.
- `generate` writes `products.jsonl`, `customers.jsonl`, `orders.jsonl` and
  `manifest.json` (seed, version, counts, SHA-256 per file). `load` generates
  the same data in memory from `--seed` (same options as `generate`:
  `--products`, `--customers`, `--orders`).
- **Customers and orders** are loaded with `load --commerce` (SHOP-081, section 10.5): 500
  customer accounts that share the password in `PERF_CUSTOMER_PASSWORD` (only its Argon2id hash is
  stored) and 5,000 historical orders with items, status events and approved simulated payments.
  Without the flag they exist only as files. Product images point at the storefront's
  `demo/placeholders/*.svg` illustrations.
- The benchmark runs thirteen scenarios in-process through the catalog use
  cases (listings with filters and facets, keyword and typo searches, product
  detail, category tree and detail; single client, 20 warm-up and 200 measured
  iterations by default) and records min, p50, p95 and max with commit SHA,
  versions, platform, CPU count, dataset version, seed and row counts.
  NFR-PERF-001 (listing and search p95 at most 300 ms) and NFR-PERF-002
  (detail p95 at most 200 ms) are defined for the PE-1 load test (SHOP-081,
  HTTP, 20 virtual users), so the result is an indicative baseline only.
  Scenarios are listed in `perf/scenarios.py`.

## 9. Command Reference

| Purpose | Command (run from) | Availability |
|---|---|---|
| Validate documentation | `python3 scripts/validate_docs.py --strict` (root) | **Available now** |
| Validator and Claude hook self-tests | `python3 -m unittest discover -s scripts/tests` (root) | **Available now** |
| Check ignore rules | `git check-ignore -v .env` (root) | **Available now** |
| Validate JSON configuration | `python3 -m json.tool .vscode/settings.json` and `.claude/settings.json` (root) | **Available now** |
| Install backend dependencies | `uv sync --locked` (`backend/`; creates `backend/.venv`) | **Available now** |
| Run the backend | `uv run python -m app` (`backend/`; host, port and shutdown timeout from settings) | **Available now** |
| Run the backend with reload | `uv run uvicorn app.main:create_app --factory --reload` (`backend/`) | **Available now** |
| Open the API documentation | `http://127.0.0.1:8000/api/v1/docs` (OpenAPI: `/api/v1/openapi.json`; development and test only) | **Available now** |
| Probe liveness and readiness | `curl -i http://127.0.0.1:8000/health/live` and `curl -i http://127.0.0.1:8000/health/ready` (backend running; ready returns 503 before start-up and during shutdown) | **Available now** |
| Backend tests with coverage | `uv run pytest --cov=app --cov-branch --cov-report=term-missing` (`backend/`; plain `uv run pytest` also works) | **Available now** |
| Backend lint | `uv run ruff check .` (`backend/`; fix with `uv run ruff check --fix .`) | **Available now** |
| Backend format check | `uv run ruff format --check .` (`backend/`; fix with `uv run ruff format .`) | **Available now** |
| Backend type check | `uv run mypy app` (`backend/`) | **Available now** |
| Backend import contracts | `uv run lint-imports` (`backend/`; contracts in `pyproject.toml`) | **Available now** |
| Run the background worker | `uv run python -m app.worker` (`backend/`; needs PostgreSQL migrated to head and Redis; Compose runs it as the `worker` service) | **Available now** |
| Worker health probe | `uv run python -m app.worker --healthcheck` or `python -m app.worker_health` (exit 0 while the job-loop and scheduler heartbeat files are fresh; the Compose healthcheck uses the latter); `python -m app.worker_health --live` (exit 0 while both loops go round, also without PostgreSQL) | **Available now** |
| Inspect jobs | `docker compose exec postgres psql -U postgres -d eshop -c "select id, job_type, status, attempts from jobs order by id desc limit 20"` (dead letters: `where dead_lettered_at is not null`) | **Available now** |
| Install frontend dependencies | `npm ci` (`frontend/`) | **Available now** |
| Run the frontend | `npm run dev` (`frontend/`; http://127.0.0.1:3000, status page `/status`) | **Available now** |
| Frontend lint | `npm run lint` (`frontend/`; ESLint, zero warnings allowed) | **Available now** |
| Frontend format | `npm run format:check` / `npm run format` (`frontend/`; Prettier) | **Available now** |
| Frontend type check | `npm run typecheck` (`frontend/`) | **Available now** |
| Frontend tests | `npm test` (`frontend/`; Vitest) | **Available now** |
| Frontend production build | `npm run build` (`frontend/`; standalone output) | **Available now** |
| Generate API types | `npm run generate:api` (`frontend/`; needs `uv` and `uv sync --locked` in `backend/`) | **Available now** |
| Rebuild the storefront theme | `npm run build:theme` (`frontend/`; after a change to `src/themes/eshop/eshop-theme.ts` or an Astryx upgrade; commit the CSS in `built/`) | **Available now** |
| Check API types for drift | `npm run check:api` (`frontend/`; fails when generated files are stale) | **Available now** |
| Start containers | `docker compose up --build -d` (root; needs `.env`) | **Available now** |
| Container state and logs | `docker compose ps`, `docker compose logs backend` (root) | **Available now** |
| Stop containers | `docker compose down` (root) | **Available now** |
| Validate Compose file | `docker compose config --quiet` (root; without `.env`: `docker compose --env-file .env.example config --quiet`) | **Available now** |
| Secret scan (Gitleaks) | `docker run --rm -v "$PWD:/repo" ghcr.io/gitleaks/gitleaks:v8.30.1 git /repo --config /repo/.gitleaks.toml --redact` (root; needs Docker; uses `.gitleaks.toml`) | **Available now** once `.gitleaks.toml` is merged |
| Python dependency audit | See [section 10.2](#102-security-checks) (`backend/`) | **Available now** |
| npm dependency audit | `npm audit --json` through `scripts/security_gate.py npm-audit`, for all three lockfiles (section 10.2) | **Available now** |
| Trivy image and config scans, SBOM | `scripts/trivy_scan.sh image <tar> <out>` / `config <out>` (root; needs Docker; section 10.2) | **Available now** |
| Start only PostgreSQL | `docker compose up -d postgres` (root; for native backend work and integration tests) | **Available now** |
| Apply migrations | `uv run alembic upgrade head` (`backend/`; current revision: `uv run alembic current`) | **Available now** |
| Back up or restore a local stack's database | `scripts/db_backup.sh <project>` / `scripts/db_restore.sh <project> <file>` (RELEASE_CHECKLIST section 4.1) | **Available now** |
| Roll back one migration | `uv run alembic downgrade -1` (`backend/`; local database only) | **Available now** |
| AI evaluation and prompt-injection suites | `uv run pytest ../tests/ai -m ai_eval` (`backend/`; needs PostgreSQL and Redis; JSON report in `tests/ai/report/` or `$AI_EVAL_REPORT`; see `tests/ai/README.md`) | **Available now** |
| Search glossary benchmark (SHOP-077) | `PYTHONPATH=. uv run python ../tests/ai/retrieval/bench.py synonyms --out FILE` (`backend/`; throwaway database with the seeded demo catalog; not run in CI; see `tests/ai/retrieval/README.md` and `docs/evaluations/search-synonyms-2026-12.md`) | **Available now** |
| Integration tests only | `uv run pytest tests/integration` (`backend/`; needs PostgreSQL and Redis running) | **Available now** |
| Generate performance dataset files | `uv run python -m perf generate --output .perf-data` (`backend/`; see section 8.2) | **Available now** |
| Load performance dataset | `POSTGRES_DB=eshop_perf uv run python -m perf load` (`backend/`; refuses non-`_perf` databases) | **Available now** |
| Benchmark catalog queries | `POSTGRES_DB=eshop_perf uv run python -m perf benchmark --output result.json` (`backend/`) | **Available now** |
| Seed demo data | `uv run python -m app.seed demo` (`backend/`; Compose: `docker compose run --rm backend python -m app.seed demo`) | **Available now** |
| End-to-end tests | `npm test` in `tests/e2e/` against a running stack (section 10.4; ADR-0013) | **Available now** (storefront, account, cart, wishlist, simulated checkout, orders and the back office) |
| AI evaluation suites | `tests/ai/` runner defined in SHOP-069 | M6 |
| Local Kubernetes | `scripts/cluster.sh up`, `images`, `proofs`, `down` (section 7.4) | **Available now** (`deploy` and `argocd`: [GITOPS.md](GITOPS.md)) |
| Checks of charts, Argo CD and monitoring | `scripts/check_charts.sh`, or one part with `--only charts`, `argocd` or `monitoring` (section 7.4; no cluster needed) | **Available now** |

A new module, or a new call between modules, needs the "Calls modules" column of ARCHITECTURE 3.3,
the module's contract in `backend/pyproject.toml` and the digest in
`tests/unit/test_import_contracts.py` changed together; the test names what is missing.

## 10. Testing, Linting and Type Checking

- Rules: `.claude/rules/testing.md`, `.claude/rules/backend.md`,
  `.claude/rules/frontend.md`.
- Run the checks below before opening a pull request; CI runs the same
  commands.
- Integration tests use PostgreSQL in Docker, not SQLite; start it with
  `docker compose up -d postgres` before running the backend checks.
- Tests never call live external services; mocks are the default.
- Report only results you actually observed.

### 10.1 Run All Checks Locally

This block mirrors the CI jobs (**available now**). Run it from the repository
root; each group stops at the first failure.

```bash
# Backend (CI jobs "Backend lint and types", "Backend tests (...)" and "Backend coverage";
# locally one unsharded run covers the same tests and the same total coverage)
(cd backend && unset VIRTUAL_ENV && uv sync --locked \
  && uv run ruff check . \
  && uv run ruff format --check . \
  && uv run mypy app perf \
  && uv run lint-imports \
  && REQUIRE_DATABASE_TESTS=1 uv run pytest --cov=app --cov=perf --cov-branch --cov-report=term-missing)

# AI evaluation suites (CI job "AI evaluation suites"; outside the backend coverage count)
(cd backend && REQUIRE_DATABASE_TESTS=1 uv run pytest ../tests/ai -m ai_eval \
  && uv run ruff check ../tests/ai && uv run ruff format --check ../tests/ai)

# Frontend (CI job "Frontend")
(cd frontend && npm ci \
  && npm run lint \
  && npm run format:check \
  && npm run typecheck \
  && npm test \
  && npm run build)

# API types drift (CI job "API types drift"; needs the backend environment above)
(cd frontend && npm run check:api)

# Repository (CI job "Repository")
python3 scripts/validate_docs.py --strict
python3 -m unittest discover -s scripts/tests
```

### 10.2 Security Checks

```bash
# Gitleaks, current history (blocking in CI); needs Docker. All refs: add --log-opts="--all"
docker run --rm -v "$PWD:/repo" ghcr.io/gitleaks/gitleaks:v8.30.1 \
  git /repo --config /repo/.gitleaks.toml --redact
# (inside a git worktree, run it from a normal clone or `git clone --mirror`: the worktree's .git is a pointer file)

# pip-audit, runtime and development (blocking: any vulnerability)
(cd backend && REQ="$(mktemp)" \
  && uv export --locked --no-hashes --format requirements-txt > "$REQ" \
  && uvx pip-audit==2.10.1 -r "$REQ" --no-deps --disable-pip; rm -f "$REQ")

# npm audit (blocking: high and critical; needs python3)
for dir in frontend tests/e2e tests/performance; do
  npm --prefix "$dir" audit --json | python3 scripts/security_gate.py npm-audit || { echo "FAILED: $dir"; break; }
done

# Exceptions are valid and unexpired
python3 scripts/security_gate.py check

# Trivy image scan, SBOM and reports (needs Docker; reports in ./out; exit code 1 = gate failed)
docker build -t eshop-backend:scan backend && docker save eshop-backend:scan -o /tmp/backend.tar
scripts/trivy_scan.sh image /tmp/backend.tar out/backend     # HIGH_GATE=report to warn on HIGH
# Trivy Dockerfile and IaC scan
scripts/trivy_scan.sh config out/config
```

`out/` holds `trivy.json`, `trivy.sarif`, `sbom.cdx.json` and a cache; keep it out of Git. Policy and
exception rules: [SECURITY.md section 15](SECURITY.md).

Dependabot proposes grouped weekly updates for uv, npm, Docker and GitHub
Actions (`.github/dependabot.yml`); review them like any other change.

### 10.3 Continuous Integration

| Workflow | Job | Blocks merge | Runs |
|---|---|---|---|
| `ci.yml` | `Backend lint and types`, `Backend tests (...)` (seven shards), `Backend coverage` (with the 80% gate), `AI evaluation suites`, `Frontend`, `API types drift`, `End-to-end (...)` (five jobs), `Repository` | Through the aggregate `CI result` (required) | Pull requests and pushes to `main`, manual |
| `security.yml` | `Gitleaks` | Yes (required) | Pull requests, pushes to `main`, weekly (Monday 06:00 UTC) and manual |
| `security.yml` | `pip-audit`, `npm audit`, `Trivy config scan`, `Security exceptions`, image scans, `Gitleaks (all refs)` | Through the aggregate `Security result` (required) | Same as Gitleaks |
| `images.yml` | `Build and scan`, `Publish`, `SBOMs for the release` | No (publishing); the scans block through `security.yml` | Version tags `v*`, manual runs, and pull requests that change the publish pipeline (dry run, no push) |
| `released-images.yml` | `Scan released images` | No | Weekly (Monday 07:00 UTC) and manual |

- Branch protection on `main` requires `CI result`, `Gitleaks` and `Security result` (section 10.3.3).
- Results: the pull request's *Checks* tab, or the repository's *Actions*
  tab. Rerun a failed job with *Re-run failed jobs*, or push a new commit.
- The backend is checked by three job kinds that run in parallel where possible (SHOP-063 closeout):
  `Backend lint and types` (Ruff, format check, mypy with a cached `.mypy_cache`, import contracts; no
  database), seven `Backend tests (...)` shards and `Backend coverage`. Each shard starts its own
  PostgreSQL 18 and ACL-protected Redis (`scripts/ci_start_services.sh`, images and digests read from
  `compose.yaml`), creates the roles and `eshop_test` with the same
  SQL files as Compose and runs its slice with `REQUIRE_DATABASE_TESTS=1` and branch coverage
  (`imports-perf and seeding`; `unit, API and search`; `integration a-h`; `integration assistant`; `integration i-o`; `integration p-v`;
  `integration w-z`). The slices
  are listed in the `matrix` of `ci.yml` and are separate databases, so the TRUNCATE-based isolation of the
  integration tests is unaffected. `Backend coverage` downloads the per-shard coverage data and JUnit files,
  fails unless the number of tests that ran equals `pytest --collect-only` with none skipped or failed,
  then runs `coverage combine`, reports the combined line and branch total in the job summary and applies
  the critical-module gate (section 10.3.2). A new
  integration test file is picked up automatically (by file-name range); a new top-level test directory must
  be added to a shard, otherwise the completeness check fails. `Repository` also validates `compose.yaml`.
- On pull requests a job runs only when its paths changed: the three backend jobs for
  `backend/**`, `tests/ai/**`, `deployment/docker/postgres/**`, `deployment/docker/redis/**` and the gate scripts they
  run, `Frontend` for `frontend/**`, `API types drift` for either,
  and all three when `ci.yml` itself changes; `Repository` always runs.
  `CI result` always reports and **fails closed** (SHOP-080): only `success` passes, and `skipped` passes
  only on a pull request whose `Detect changes` job succeeded and reported exactly `false` for that job's
  area. A failed `Detect changes`, an unexpected skip (any skip on a push, manual or scheduled run, or on
  a changed area), a failure or a cancellation fails the check. `Repository` and `Detect changes` always
  run. Every job runs on pushes to `main`. The same rule protects `Security result` (PR #128).
- `End-to-end` runs for changes to `frontend/**`, `backend/**`, `compose.yaml`, `deployment/docker/**` or
  `tests/e2e/**` (and `ci.yml`). It is split by Playwright project over five parallel jobs, each with its
  own runner and Compose stack (`desktop 1/2`, `desktop 2/2`, `mobile and fallback`, `rate limit`,
  `resilience`); the `ratelimit` and `resilience` projects lock the client address or stop services, so each
  runs alone on its own stack. A test in `scripts/tests/test_ci_workflows.py` fails when a project of
  `tests/e2e/playwright.config.ts` is not scheduled. Each job builds the Compose images through
  `docker/bake-action` with the GitHub Actions layer cache (written by one job), starts the stack with
  throwaway random passwords, seeds the demo catalog, runs its projects, uploads the HTML report and traces
  on failure and always runs `docker compose down -v` (CI only). Chromium is installed by
  `scripts/ci_chromium_deps.sh`: the runner image already has the libraries it links, so apt (slow mirrors
  once used up the job limit on extra fonts) runs only when `ldd` reports one missing, for at most 300 s. Timeout 15 minutes per job (the slowest job takes about 6 minutes; the single job needed 14 before the split).
- Timeouts keep typical durations at or below about 60% of the limit: lint and types 10 minutes, each test
  shard 12, coverage 8, Frontend 10, End-to-end 15 (per job). The CI target for the backend is under 8 minutes of
  wall-clock time; dependency caches are used for uv, npm and mypy.
- SHOP-082 adds a `Log leakage scan (AC-036)` step to each backend shard, `AI evaluation suites`,
  `Frontend`, `Repository` and `End-to-end`: it runs after failed tests too (never when cancelled), fails on any finding, and uploads the
  scanned logs only when clean (the masked report always); see section 10.3.1.
- Reproduce a failure locally with the matching command in section 10.1.

### 10.3.1 Log leakage scan (SHOP-082, AC-036)

CI scans the logs and console output of every test job for secrets (sources and rules:
docs/SECURITY.md section 14). Missing evidence fails: each expected source is named after the report
path, and there must be at least one secret value to search for. To run it locally (from `backend/`, with
PostgreSQL and Redis configured as in section 10.1; use directories outside the repository, and keep the
secrets file private and delete it when done):

```bash
export LOG_LEAK_SCAN_DIR=/tmp/leak/logs LOG_LEAK_SECRETS_FILE=/tmp/leak/secrets.txt
mkdir -p "$LOG_LEAK_SCAN_DIR"
uv run pytest tests 2>&1 | tee "$LOG_LEAK_SCAN_DIR/pytest-console.log"   # or ../tests/ai -m ai_eval
python3 ../scripts/log_leak_scan.py --secrets-file "$LOG_LEAK_SECRETS_FILE" --report /tmp/leak/report.json \
  --expect pytest.log --expect pytest-console.log --expect worker.log --expect mcp-server.log "$LOG_LEAK_SCAN_DIR"
# optional: scripts/ci_log_leak_scan.sh <logs> <secrets> <report> <source>... also runs the pinned Gitleaks (Linux x64)
```

Frontend and script output are captured with `scripts/log_leak_run.py --log <dir>/vitest.log --secrets
<file> -- npm test` (from `frontend/`, adjust the script path). `python3 scripts/e2e_capture_check.py`
proves the browser capture without a stack (needs `npm ci` and Chromium in `tests/e2e/`). For the end-to-end
stack, `export E2E_SECRETS_FILE=/tmp/leak/e2e-secrets.txt E2E_BROWSER_LOG=/tmp/leak/e2e/browser-console.log`
before `npm test` in `tests/e2e/` (CI runs keep no trace, video or HTML report; to debug a CI failure,
reproduce it locally without `CI` set), then save each service's
`docker compose logs --no-color --no-log-prefix <service>` into a directory and scan it with
`--secrets-file "$E2E_SECRETS_FILE"`, a second file written by `scripts/log_leak_run.py --env-file
<stack env file> --secrets <file>`, and one `--expect` per source. Exit status: 0 clean, 1 findings,
2 input error or missing evidence. Output never shows the secret. Unit tests:
`python3 -m unittest discover -s scripts/tests`.

### 10.3.2 Coverage gate, caching and image publishing (SHOP-080)

**Critical-module coverage gate (AC-033).** `Backend coverage` runs `scripts/coverage_gate.py` on the combined
coverage. The seven critical areas of `.claude/rules/testing.md` map to packages in
`scripts/coverage_critical_modules.toml` and each must reach 80% line coverage (sum of statements over its
files, not an average of files):

| Area | Packages and files (under `backend/`) |
|---|---|
| auth | `app/modules/auth/*` |
| pricing | `app/core/shipping.py`, `app/modules/cart/domain.py`, `app/modules/catalog/price_*.py`, `app/modules/imports/price_*.py` |
| cart | `app/modules/cart/*` |
| checkout | `app/modules/orders/` customer path (checkout, domain, transitions, service, repository, router, schemas, models, errors, presenters, dependencies), `app/modules/payments/*` |
| inventory | `app/modules/inventory/*` |
| imports | `app/modules/imports/*`, `app/modules/catalog/import_*.py` |
| gatekeeper | `app/platform/gatekeeper/*` |

The gate fails below 80%, for a module without measured statements and for a pattern that matches no file
(a rename cannot silently drop code). It also fails for a **new unmapped file**: every file under a critical
root (`[unmapped] roots`) must be mapped to a module or listed in `[unmapped] allowed` (today only the
admin, analytics, metrics and tracking parts of `orders`), so new checkout or auth code cannot escape
measurement; adding a file to `allowed` is a reviewed decision. The table is written to the job summary. Reproduce locally from
`backend/` after a full `pytest --cov=app --cov-branch` run: `uv run coverage json -o coverage.json &&
python3 ../scripts/coverage_gate.py coverage.json`. Numbers at the SHOP-080 baseline are in
`docs/evaluations/ci-cd-2026-12.md`.

**Caching.** uv (`setup-uv` cache keyed by `uv.lock`), npm (`setup-node` cache keyed by the lockfiles),
mypy, Playwright browsers, the Trivy database and Docker layers (`type=gha` buildx cache: per image and
architecture and UTC day in `image-security.yml`, one `e2e-stack` scope for the end-to-end images). Images
that may be published are built without a layer cache: the Dockerfiles run `apt-get`/`apk upgrade` to take
security fixes, and a cached layer would keep an old, vulnerable package set (seen once: a cached Alpine layer
failed the HIGH gate).

**Image publishing (ADR-0025).** `images.yml` builds each image once per architecture (`amd64` on
`ubuntu-latest`, `arm64` natively on `ubuntu-24.04-arm`, both free for public repositories; **only amd64 is
published for now, see below**), scans it with
the Trivy policy of `scripts/trivy_scan.sh` and produces the CycloneDX SBOM (`image-security.yml`). The scan
job exports the scanned archive and reports its SHA-256 and image ID as job outputs; the publish job checks
the downloaded archive and the loaded image against those outputs, then pushes that image (nothing is
rebuilt). Only a version tag (`vMAJOR.MINOR.PATCH[-pre]`) whose commit is an ancestor of `main`, or a manual
run on `main` or on such a tag, publishes; the `plan` job fails otherwise. It also fails unless the commit is proven
green (`scripts/release_gate.py`, `actions: read`): the latest `ci.yml` and `security.yml` runs on `main` for exactly
that commit (push, weekly or manual; never pull request or tag runs) succeeded, with `CI result`, `Security result`
and `Gitleaks`. It does not wait: a tag pushed while those runs are still going is refused, and *Re-run failed jobs*
publishes once they are green. Images go to
`ghcr.io/<owner>/eshop-ai-backend` and `eshop-ai-frontend` as `sha-<commit>-<arch>`, then the multi-arch
`sha-<commit>` and, for a tag, `<version>` (logic and tests: `scripts/publish_images.sh`,
`scripts/tests/test_publish_images.py`). No tag is ever overwritten and there is no `latest`: an existing
architecture tag fails the run unless the commit tag of a complete earlier publish exists (then it is kept),
and an existing `<version>` tag must already point at the same image. So a manual run on `main` followed by a
version tag on the same commit works: the second run keeps the first run's images and only adds the version
tag. A partial publish (architecture tags without the commit tag) is repaired by deleting those package
versions and re-running. Pull requests and `main` pushes build and scan in `security.yml` but never push.
`packages: write` exists only in the two publish jobs and `contents: write` only in `SBOMs for the release`,
which attaches `eshop-ai-<image>-<arch>.sbom.cdx.json` to the release of the tag when that release exists (it
only adds assets, never replaces them, and never creates a release) and always keeps them as the
`release-sbom` artifact (90 days). Before that, every SBOM must name the image ID of the published image
(`scripts/verify_sbom.sh`); a mismatch fails the job and attaches nothing, which happens when a second version tag is
put on a published commit (RELEASE_CHECKLIST section 3). `released-images.yml` rescans the images of every release
that is not a draft or pre-release each week (`scripts/scan_released.sh`, fails on CRITICAL). Manual run: *Actions, Images, Run workflow* on `main`. The cost is $0
(public packages).

**Published architectures (SHOP-083).** `PUBLISH_PLATFORMS` at the top of `images.yml` is the single switch;
it is `amd64` because Alpine v3.24 aarch64 still ships busybox 1.37.0-r32 and the fix for CVE-2026-124747
(HIGH, r35) is x86_64 only. No vulnerability exception was added. While arm64 is off, its jobs
(`arm64 information (...)`) run on pull requests and manual runs only, warn on HIGH findings, gate nothing and
are not required checks; the run summary says "arm64 not published". `sha-<commit>` and `<version>` are an
image index whose only entry is the scanned amd64 digest (buildx always builds an index; the publish script
verifies the entries, see ADR-0025). To restore arm64: when the aarch64 package is fixed, set
`PUBLISH_PLATFORMS: amd64 arm64`; the arm64 scan jobs then gate and the same index gets a second entry.
Local arm64 development builds natively and is unaffected.

**Repository settings (owner-approved, created 2026-12-18).** The environment `release` (used by the three
publishing jobs) allows deployment from branch `main` and tags `v*` only, and the ruleset `release tags` on
`refs/tags/v*` restricts creation, update, deletion and non-fast-forward updates to the admin bypass. Together
with the workflow checks (semantic version, commit on `main`, immutable tags) they are the guard of the
publish path.

### 10.3.3 Required checks and the ruleset (SHOP-080)

The `main` ruleset requires exactly these status checks: `CI result`, `Gitleaks` and `Security result`.
History: `Security result` was added on 2026-12-17, approved by the project owner and verified by PR #135
(an expired exception made the check fail and `mergeStateStatus` was `BLOCKED`; the PR was closed without
merging). `CI result` and `Security result` each aggregate every job of their workflow and fail closed.

### 10.3.4 Negative tests (SHOP-080, AC-034)

Failing categories were proven with throwaway draft pull requests that were closed without merging, and
their branches deleted. See `docs/evaluations/ci-cd-2026-12.md` for the pull request numbers, the failed
check of each and the `mergeStateStatus` (`BLOCKED`).

### 10.4 End-to-End and Accessibility Tests (SHOP-039, SHOP-046, ADR-0013)

Playwright Test with axe-core (WCAG 2.2 A and AA) in `tests/e2e/`, an npm project of its own.
Projects: `desktop` (Chromium, 1280 px), `mobile` (Chromium, 360 px, touch) `fallback`, `ratelimit` (alone, because exhausting the sign-in limit locks the client address for a minute)
and `resilience` (last of all, see below).

```bash
# 1. A stack with the demo catalog. The override raises only the registration, search and password reset
#    limits (the suite creates synthetic accounts such as e2e-<random>@example.test), caps the back-off at 60 s
#    and enables notifications for the password reset spec: the worker mails the Mailpit service. The override
#    needs a throwaway sealing key in the env file the stack starts with (generate one per run, never commit it):
cp .env.example /tmp/e2e.env   # then set the passwords as in section 7, plus:
sed -i "s|^NOTIFICATION_ENCRYPTION_KEY=.*|NOTIFICATION_ENCRYPTION_KEY=$(openssl rand -base64 32 | tr '+/' '-_')|" /tmp/e2e.env
sed -i "s|^AI_KEY_SALT=.*|AI_KEY_SALT=$(openssl rand -hex 32)|" /tmp/e2e.env   # assistant key HMAC (SHOP-082)
export COMPOSE_ENV_FILES=/tmp/e2e.env
docker compose -f compose.yaml -f tests/e2e/compose.e2e.yaml up -d --build --wait
docker compose -f compose.yaml -f tests/e2e/compose.e2e.yaml run --rm backend python -m app.seed demo
# Next to another Compose project: use `-p eshop_e2e`, other *_PORT values, FRONTEND_PROXY_SUBNET and
# FRONTEND_PROXY_IP, and set E2E_FRONTEND_ORIGIN to the frontend origin (see the override file).

# 2. The suite (from tests/e2e/)
cd tests/e2e && npm ci && npx playwright install chromium
BASE_URL=http://127.0.0.1:3000 npm test                       # all projects (E2E_MAILPIT_URL, default http://127.0.0.1:8025)
BASE_URL=http://127.0.0.1:3000 npx playwright test --project=desktop specs/a11y.spec.ts
npm run typecheck && npm run report                           # type check; open the HTML report
```

- Resilience and stack checks (SHOP-078). The `resilience` project (`specs/resilience.spec.ts`) runs last, alone
  and without retries; it stops Redis and pauses PostgreSQL on the stack under test through `docker compose`
  (`support/compose.ts`; set `COMPOSE_PROJECT_NAME`, `COMPOSE_FILE` and `COMPOSE_ENV_FILES` as for the
  administrator helper, and `E2E_BACKEND_URL` to the published backend origin for `/health/*`, default
  `http://127.0.0.1:8000`). It asserts the documented behaviour of ARCHITECTURE 12.5 (Redis down: readiness stays
  up, catalog and search work, sign-in, checkout and assistant turns answer a safe 503, nothing is sold; PostgreSQL
  paused: not ready, safe 503, liveness 200) and recovery without a restart, then that the worker survives a
  database outage and runs an import job. `python3 tests/e2e/stack/check_stack.py` (standard library only, run by
  CI after `up --wait`) asserts health, non-root, read-only, `cap_drop: ALL`, `no-new-privileges`, loopback-only ports,
  empty extra database credentials, the worker healthcheck with a stale heartbeat and the frontend security
  headers. `python3 tests/e2e/stack/check_fresh_catalog.py <seed command>`
  loads the data of a new stack and checks the home page around it: empty before, filled with the first request after. `admin-mfa` needs `MFA_ENCRYPTION_KEY` in the env file (generate it like the notification key above).
- The suite reads everything it needs from the stack (categories, brands, search terms) through the API;
  it makes no external network calls and uses synthetic data only. Traces, screenshots and videos are kept
  on failure only (`tests/e2e/test-results`, ignored by Git).
- Commerce specs (`cart`, `wishlist`, `checkout`, `idempotency`, `orders`, `account`, `commerce-pages`) buy only the
  eight cheapest in-stock products (picked at random per test), a few units per test; a product that sells out
  fails a spec on a stack reused for many runs, so re-seed first. `concurrency` drains one low-stock product per run (12
  customers check out at once; every answer must be 201 `paid` or 409) and skips when none is left; re-run
  `python -m app.seed demo` to restore the stock levels. Sign-ins from one address are charged up front, so
  the suite signs in sequentially, never in parallel.
- Back-office specs (SHOP-046: `admin-products`, `admin-inventory`, `admin-orders`, `admin-audit`, `admin-accounts`,
  `admin-security`, `admin-a11y`, `admin-responsive`) need administrators. The suite creates one synthetic
  administrator per worker with `docker compose exec -T -e ESHOP_ADMIN_PASSWORD backend python -m app.manage
  create-admin` (section 8.0), so the Compose variables `COMPOSE_PROJECT_NAME`, `COMPOSE_FILE` and
  `COMPOSE_ENV_FILES` must select the stack under test (the CI job sets them). Passwords are random per run and
  never committed; each spec creates and archives its own category and product. Details: `tests/e2e/README.md`.
- `password-reset` (CW password reset, SHOP-057): registers a synthetic customer, signs in a second browser context,
  requests a reset (the same generic message for an unknown address), reads the email through Mailpit's HTTP API
  (`E2E_MAILPIT_URL`, default `http://127.0.0.1:8025`, published on 127.0.0.1 only), opens the link (the token is in
  the fragment and leaves the address bar), sets a new password, then checks that the old password fails, the new one
  works, the other context is signed out on its next request and the link cannot be used twice. It needs the
  override above (`FEATURE_NOTIFICATIONS`, `MAIL_CATCHER_HOST`, the sealing key) and the `worker` service.
- Against a stack with the default limits registrations are capped at 10 per hour per address, and the
  rate-limit spec needs the 60 s back-off cap; use the override.

### 10.5 Performance baseline on PE-1 (SHOP-081, ADR-0024)

`tests/performance/` holds the k6 scripts, the runner, the Lighthouse runner and the INP method; see
its `README.md` for the full description. The dataset (`backend/perf/`, section 8.2) now also loads
customers and orders: `uv run python -m perf load --commerce` (the customers' shared password comes from
`PERF_CUSTOMER_PASSWORD`, never from a file in the repository) and `uv run python -m perf workload --output FILE`
writes the seeded request pool for k6.

```bash
export PERF_PROJECT=eshop-perf PERF_IMAGE_TAG=perf PERF_PORT_BASE=18700   # never the tag `local`
tests/performance/run.sh stack-up && tests/performance/run.sh seed
tests/performance/run.sh all                        # about 1.5 hours: 3x every test, Lighthouse, INP
tests/performance/run.sh summary && tests/performance/run.sh stack-stop
```

The machine must be otherwise idle (the runner records the load and waits or aborts). Private files go to
`~/.eshop-perf/<project>` (outside the repository), summaries to `docs/evaluations/raw/`. `PERF_SMOKE=1`
shortens every duration for a functional check; the manual workflow `perf.yml` runs that smoke on a hosted
runner. Results and the method are in `docs/evaluations/performance-baseline-2026-12.md`.

## 11. API Documentation and Frontend Types

**Available now** (SHOP-010, SHOP-015, SHOP-017).

- FastAPI serves the OpenAPI document at `/api/v1/openapi.json` and
  interactive documentation locally (disabled or protected outside local
  development).
- Frontend types are generated from that document (openapi-typescript,
  ADR-0010) and committed. `npm run generate:api` (`frontend/`) exports the
  document with `backend/scripts/export_openapi.py` and regenerates
  `src/lib/api/schema.d.ts`; `npm run check:api` fails when the committed
  files are stale (CI job `API types drift`). Both need `uv` and the backend
  environment (`uv sync --locked` in `backend/`); run `unset VIRTUAL_ENV`
  first if another virtual environment is active. Never hand-write
  duplicate request or response types.
- Regenerate whenever a backend route, request or response schema changes,
  and commit **both** generated files (`src/lib/api/openapi.json` and
  `src/lib/api/schema.d.ts`) with the change that caused it.
- Run both servers natively as in section 2.2 and open
  <http://127.0.0.1:3000/status>. The frontend reads `BACKEND_INTERNAL_URL`
  at runtime (default `http://127.0.0.1:8000`) and proxies `/api/v1/*` to it.

## 12. Debugging and Troubleshooting

| Symptom | Check |
|---|---|
| Port 3000 or 8000 already in use | `lsof -nP -iTCP:8000 -sTCP:LISTEN` (or `:3000`); stop the process, or override: `BACKEND_PORT=8010 uv run python -m app`, `PORT=3010 npm run dev`, and for Compose `BACKEND_PORT` or `FRONTEND_PORT` in `.env` |
| uv warns that `VIRTUAL_ENV` does not match the project environment | Another virtual environment is active; run `deactivate` or `unset VIRTUAL_ENV`, then repeat the command (uv uses `backend/.venv`) |
| `ValidationError` when the backend starts | An environment or `.env` value is invalid; the message names the setting. Typical causes: `ALLOWED_ORIGINS` with a path, `*` or `http://` while `APP_ENV` is `staging` or `production`; a non-boolean feature flag; unsupported `LOG_FORMAT` |
| Frontend `/status` shows "Backend unreachable" | The backend is not running or `BACKEND_INTERNAL_URL` points elsewhere; check `curl http://127.0.0.1:8000/health/ready`. In Compose the value is `http://backend:8000` and is set for you |
| 403 `origin_not_allowed` on a POST, PUT, PATCH or DELETE | The browser `Origin` is not in `ALLOWED_ORIGINS`; add the exact origin (scheme, host, port) and restart the backend |
| `npm run check:api` reports stale types | Run `npm run generate:api` in `frontend/` and commit `openapi.json` and `schema.d.ts`; if it cannot run, see the `VIRTUAL_ENV` row and run `uv sync --locked` in `backend/` |
| `docker compose build` fails while fetching fonts | The frontend build downloads Google fonts; check network, proxy and VPN, then rebuild |
| A container is `unhealthy` or restarting | `docker compose logs backend` (or `frontend`); `docker inspect --format '{{json .State.Health}}' "$(docker compose ps -q backend)"`; the startup `ValidationError` row also applies |
| `npm ci` or `npm run dev` refuses to run (`EBADENGINE`) | Node.js is not 26.x; run `nvm use` (or `fnm use`) in `frontend/` and check `node --version` |
| Gitleaks reports a finding | Treat it as a leak: rotate or revoke the secret, remove it from the code, and ask the owner how to handle history. Add an allow-list entry only for a verified false positive, never for a real secret |
| Backend cannot reach PostgreSQL or Redis | `docker compose ps` and service health; host and port in `.env`; use service names inside Compose, `localhost` outside |
| `/health/ready` returns 503 while `/health/live` is 200 | PostgreSQL is unreachable or rejects the credentials: `docker compose ps postgres`, then `docker compose logs postgres`; the backend log shows `Database readiness check failed` (details are not logged) |
| `docker compose up` stops with `required variable POSTGRES_PASSWORD is missing` | Create `.env` from `.env.example` (section 2.2) |
| `password authentication failed` after editing `.env` | Roles keep the passwords they were created with; run `ALTER ROLE ... PASSWORD` as `postgres`, or recreate the volume with `docker compose down -v` (deletes local data) |
| `migrate` exits with a non-zero code | `docker compose logs migrate`; the last line says whether PostgreSQL did not answer, refused the role, or another run held the lock (nothing was changed in these cases). Otherwise fix the migration, then `docker compose up -d` again |
| Integration tests are all skipped | PostgreSQL is not running or `.env` is missing; start it with `docker compose up -d postgres` |
| `permission denied for schema public` | DDL was attempted as the application role; run migrations with `uv run alembic upgrade head`, which uses the migration role |
| Sign-in works but requests fail with 403 | Missing CSRF header or mismatched origin; check the browser's request headers |
| Session cookie not sent | Frontend and API must be reached through the same origin; `Secure` cookies need HTTPS outside local development |
| VS Code uses the wrong Python | Select `backend/.venv/bin/python` |
| Slow containers on Apple Silicon | An amd64-only image is being emulated; use a multi-architecture image |
| Generated API types are stale | Regenerate the types and commit them |
| Need request details | Every log line and error response has a correlation ID; search logs for it |

Debugging rules: never paste secrets, session IDs or `.env` contents into
issues, logs or AI prompts; use synthetic data for reproductions.

### 12.1 Backend Logging

Run from `backend/`:

```bash
LOG_LEVEL=DEBUG uv run python -m app        # verbose output
LOG_FORMAT=console uv run python -m app     # human-readable lines
curl -i -H 'X-Request-ID: my-test-request-01' http://127.0.0.1:8000/api/v1/docs
curl -i http://127.0.0.1:8000/health/live    # 200 {"status":"ok"}
curl -i http://127.0.0.1:8000/health/ready   # 200 {"status":"ready"}, 503 {"status":"not_ready"} otherwise
```

The response echoes `X-Request-ID` (invalid values are replaced by a
generated one); search the logs for it. Example JSON line:

```json
{"timestamp": "2026-11-28T12:55:21.787Z", "level": "INFO", "service": "eshop-backend", "logger": "app.api.access", "event": "request completed", "correlation_id": "my-test-request-01", "method": "GET", "route": "/api/v1/example/{id}", "status_code": 200, "response_aborted": false, "duration_ms": 0.166}
```

With tracing on, the lines of a recorded request or job also carry `trace_id`, the ID to look up in Jaeger.

### 12.2 Frontend Server Logs

The container and `npm start` write one JSON object per line, with the
backend's field names and `service: "eshop-frontend"` (ARCHITECTURE 3.8).
`next dev` keeps Next.js's readable output. Search both services' logs for
one `correlation_id` to follow a request. For an error, use `exc_type`,
`exc_frames`, `code` and `digest` (the error page's digest); messages are
deliberately absent, so reproduce under `next dev` to read them.
An error whose message was changed after it was created has no `exc_frames`.
Records are dropped, and the server keeps serving, when nothing reads stdout.

## 13. Branch Workflow

Follow `CLAUDE.md` section 10 and [CONTRIBUTING.md](../CONTRIBUTING.md).

```bash
git switch main && git pull --ff-only
git switch -c docs/SHOP-004-security-dev-config
# work, run checks, commit with Conventional Commits
git push -u origin docs/SHOP-004-security-dev-config   # requires owner approval when AI-assisted
```

## 14. Local Development versus Cloud Environments

| Aspect | Local (development) | Cloud (staging, demo production) |
|---|---|---|
| Status | Approved; available from M1 | Deferred (UD-01); requires cost approval |
| Platform | Native processes or Docker Compose; kind from M8 | Platform chosen in SHOP-093 |
| Data | Deterministic demo seed | Demo seed only |
| AI | Mock provider | Mock by default; real provider only with approval and a token budget |
| Secrets | `.env` (git-ignored) | Managed secrets service |
| TLS and cookies | HTTP on localhost; `Secure` cookie flag off | HTTPS; `Secure` and `__Host-` cookies |
| Images | Built locally | Immutable images promoted by digest |
| Cost | Zero | Estimated and approved before creation; torn down when idle |
| Access | Developer only | Defined per environment; no direct manual changes (GitOps) |

Environment differences are configuration only; the same code and images
run everywhere ([ARCHITECTURE section 10](ARCHITECTURE.md#10-devops-architecture)).
