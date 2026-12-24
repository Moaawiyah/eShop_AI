# eShop_AI

A cloud-native-style, AI-assisted electronics storefront and back office, built as an educational,
non-commercial portfolio project to demonstrate software engineering, DevOps, infrastructure as code,
observability, AWS and agentic AI. It runs **locally** in Docker with one command.

> **Disclaimer.** Educational project, not a shop. **Payments are simulated** (no card data is ever collected),
> **customers, orders and prices are synthetic or simulated** (see the two catalog profiles below), the **AI assistant runs on a deterministic mock provider** (the real-provider
> adapter is disabled and gated; no paid API is used), and the project is **local only**: it is not deployed
> to AWS or any cloud and is not production-ready for real commerce.

> **Status (2026-12-19): M0 to M7 are complete and accepted by the owner** (Docker, integration testing, security
> scanning, mature CI/CD and the MVP release in M7). The current release is
> [v0.2.1](https://github.com/Moaawiyah/eShop_AI/releases/tag/v0.2.1) ([notes](docs/releases/v0.2.1.md)), which fixes
> the defects found by the M0–M7 audit; `v0.1.0-portfolio` and `v0.2.0` stay available. Images are on GHCR for amd64:
> `ghcr.io/moaawiyah/eshop-ai-backend` and `ghcr.io/moaawiyah/eshop-ai-frontend`; arm64 publishing is deferred
> until Alpine ships the aarch64 busybox fix for CVE-2026-124747. Deferred: SHOP-009, SHOP-060,
> SHOP-072, SHOP-074 (needs paid API approval) and SHOP-125. **Planned, not built:** Kubernetes, Helm, Argo CD,
> the observability stack, AWS staging and the DevOps AI assistant (M8 and later).

## Two catalog profiles

| | `synthetic` (default) | `realworld` (SHOP-128) |
|---|---|---|
| Products | Fictional brands and models, deterministic | Real products; every value links its source |
| Used by | CI, tests, benchmarks, development, this repository's images | Portfolio showcase on the owner's machine |
| Prices, stock, orders, payment, delivery | Simulated | **Simulated and labelled as such; nothing is sold** |
| Reviews and ratings | Synthetic, labelled | None: no opinion about a real product is invented |
| Photographs | Generated placeholders | Wikimedia Commons with author and licence, else a "No verified photo" placeholder |

The profiles never share a database, Redis database, media folder or container. The real catalog itself is third-party
material and is **not in this repository or its images**: a fresh clone gets the code, not the products
([ADR-0029](docs/adr/0029-realworld-catalog-profile.md), [sources](docs/integrations/realworld-sources.md)).
Brand and product names belong to their owners and only identify the products; the project is not affiliated with
or endorsed by any of them.

## Screenshots

Taken from a local stack started with `scripts/up.sh --seed` (synthetic accounts, mock assistant). The storefront
pictures show the design on `main` (SHOP-127), which is newer than `v0.2.1`, with the `synthetic` catalog. Full set in
[docs/screenshots/](docs/screenshots/).

| Storefront | Listing with facets | Product |
|---|---|---|
| [![Home](docs/screenshots/01-home-desktop.png)](docs/screenshots/01-home-desktop.png) | [![Listing with facets](docs/screenshots/02-listing-facets-desktop.png)](docs/screenshots/02-listing-facets-desktop.png) | [![Product](docs/screenshots/03-product-desktop.png)](docs/screenshots/03-product-desktop.png) |
| [Cart](docs/screenshots/04-cart-desktop.png) | [Checkout, simulated payment](docs/screenshots/05-checkout-simulated-payment-desktop.png) | [Order confirmation](docs/screenshots/06-order-confirmation-desktop.png) |
| [Assistant (mock provider)](docs/screenshots/07-assistant-grounded-answer-desktop.png) | [Dark mode](docs/screenshots/08-home-dark-desktop.png) | [Mobile home](docs/screenshots/09-home-mobile.png), [mobile product](docs/screenshots/10-product-mobile.png) |
| [Admin dashboard](docs/screenshots/11-admin-dashboard.png) | [Product editor](docs/screenshots/12-admin-product-editor.png) | [Inventory](docs/screenshots/13-admin-inventory.png) |
| [Import dry run](docs/screenshots/14-admin-import-dry-run.png) | [Import job detail](docs/screenshots/15-admin-import-job-detail.png) | [Price sync approvals](docs/screenshots/16-admin-price-sync-approvals.png) |
| [Audit log](docs/screenshots/17-admin-audit-log.png) | [MFA setup (before enrolment)](docs/screenshots/18-admin-mfa-setup-start.png) | |

## Features

**Implemented**

- Customer storefront: catalog across eight categories, typo-tolerant search with facets and a synonym
  glossary, comparison, cart, wishlist, accounts (Argon2id, Redis sessions, CSRF, rate limits), simulated
  checkout with idempotent orders and atomic stock, order history with simulated tracking, saved addresses.
- Back office: four roles, append-only audit log, product, category, inventory, order and customer
  administration, KPI dashboard and sales analytics, TOTP MFA, session management.
- Platform: PostgreSQL-backed job runner with a worker, retries and dead-letter queue; internal SDK with an
  SSRF-guarded HTTP client; Gatekeeper (quotas, spending and token budgets); CSV and JSON imports with dry
  run, duplicate review and price history; simulated price synchronization with approvals; password reset
  through a local mail catcher.
- AI shopping assistant on the mock provider: grounded recommendations, comparisons, budgets, five read-only
  MCP catalog tools, keyword-search fallback, evaluation and injection suites in CI.
- DevOps: hardened multi-stage images, Docker Compose modes, GitHub Actions with fail-closed required checks,
  Gitleaks, pip-audit, npm audit, Trivy, SBOMs, coverage gate, Playwright end-to-end tests in CI, an image
  publishing workflow that runs only on version tags.

**Planned** (not implemented): kind, Helm and Argo CD; Prometheus, Grafana and OpenTelemetry; Terraform and
cost-approved AWS staging; DevOps AI assistant; semantic retrieval (deferred, ADR-0023); a real LLM provider
(needs paid API approval).

## Quality (real numbers from main CI, commit `6a4bf81`)

| Measure | Result |
|---|---|
| Backend tests | 3,514 passed, 0 skipped; 99% coverage; each of 7 critical modules at least 98.7% (gate 80%) |
| Frontend tests | 761 passed |
| End-to-end (Playwright, production images, with accessibility scans) | 327 passed |
| AI evaluation (mock provider) | 40/40 queries, 34/34 injection cases |
| Security scans | Gitleaks, pip-audit, npm audit, Trivy: green; 0 CRITICAL in both images |
| Performance (PE-1 limits, one shared laptop) | listing and search p95 169 ms; product p95 16 ms; checkout p95 23 ms; Lighthouse mobile LCP 0.94 to 2.16 s |
| Fresh clone to healthy stack | 42 s with a warm Docker cache |

Provenance and limits: [release notes](docs/releases/v0.2.0.md), [performance baseline](docs/evaluations/performance-baseline-2026-12.md),
[CI/CD evaluation](docs/evaluations/ci-cd-2026-12.md).

## Quick start

Docker Desktop only (no accounts, keys or cloud access; secrets are generated locally):

```bash
git clone https://github.com/Moaawiyah/eShop_AI.git && cd eShop_AI
scripts/up.sh --seed    # build, migrate, seed the demo catalog, wait until healthy
# storefront http://127.0.0.1:3000, API docs http://127.0.0.1:8000/api/v1/docs, Mailpit http://127.0.0.1:8025
scripts/up.sh down      # stop (keeps data)
```

A 5 to 8 minute walkthrough is in [docs/DEMO.md](docs/DEMO.md).

## Objectives

- Build a realistic storefront and back office on a clean, modular architecture.
- Add an AI shopping assistant grounded in live catalog data, with strict
  safety and cost controls.
- Practise production-style DevOps: containers, CI/CD with security scanning,
  Kubernetes, GitOps, observability and cost-aware AWS deployment.
- Document decisions, risks and trade-offs the way a professional team would.

## Capabilities

| Area | Capabilities (implemented except the DevOps AI assistant, which is planned) |
|---|---|
| Customers | Catalog browsing across eight electronics categories, keyword search with facets, product comparison, cart and wishlist, simulated checkout, order history and tracking |
| Administrators | Product, category and inventory management, order processing, role-based access, audit log, dashboard, CSV/JSON product imports, price synchronization approvals |
| AI shopping assistant | Natural-language product search, budget-aware recommendations, specification explanations and comparisons, always grounded in catalog data through read-only MCP tools |
| DevOps AI assistant (planned, M11) | Log, CI failure and alert summaries, incident reports and Jira incident drafts; read-only, and nothing is submitted or remediated without human approval |

### AI shopping assistant (M6)

**Implemented and accepted (2026-12-17, mock provider, local operation):**

- A LangGraph assistant that recommends, compares and explains specifications from live catalog
  data; the model returns only validated structured output and has no tool authority. Prices,
  availability and images come only from the catalog; customers see availability categories, never
  stock counts.
- **Mock provider by default.** The Anthropic adapter is disabled by default, needs explicit owner
  approval and a budget, and is never called in tests or CI. No paid API is used.
- Streaming responses (`FEATURE_AI_ASSISTANT_STREAMING`, off by default) with a plain-request
  fallback, and a keyword-search fallback when AI is disabled, over budget or unavailable.
- Five read-only MCP catalog tools used in-process, plus an optional local stdio MCP server for
  development (off by default, public catalog only): [docs/mcp/README.md](docs/mcp/README.md).
- Gatekeeper token and spend budgets, rate limits and content-free `ai_turn` telemetry.
- Evaluation and prompt-injection suites in CI on the mock provider (`tests/ai/`).

**Planned or not done:** semantic retrieval (deferred, ADR-0023), real-provider evaluation and
first-token latency measurement (needs paid API approval, SHOP-074), Prometheus AI metrics (M8),
MCP over HTTP (out of scope, ADR-0021) and the DevOps AI assistant (M11). Limits and behaviour:
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) section 9.3.

## Architecture

A FastAPI **modular monolith** with a Next.js frontend, PostgreSQL and Redis
([ADR-0001](docs/adr/0001-monorepo-and-modular-monolith.md)). AI runs as a
backend module, not a separate service
([ADR-0002](docs/adr/0002-ai-inside-backend.md)).

```mermaid
flowchart LR
  user(["Shopper or administrator"]) --> fe["Next.js frontend"]
  fe -->|"/api/v1, cookie session + CSRF"| api["FastAPI modular monolith<br/>catalog, cart, orders, admin, AI"]
  api --> pg[("PostgreSQL")]
  api --> redis[("Redis")]
  worker["Worker process"] --> pg
  worker --> redis
  api --> sdk["Internal SDK + Gatekeeper"]
  worker --> sdk
  sdk -->|"mock by default"| ext["LLM providers, product data sources, Jira"]
  wd["Watchdog"] -.->|"health and queue checks"| api
```

- **Internal SDK:** every external service is reached through typed,
  mockable interfaces with timeouts, bounded retries and validated responses
  ([ADR-0003](docs/adr/0003-internal-sdk-and-provider-abstraction.md)).
- **Gatekeeper:** one place for inbound rate limits, outbound API quotas and
  AI token budgets, with defined fallbacks.
- **Watchdog:** aggregates dependency health, queue and dead-letter depth;
  it reports, it never remediates on its own.

The containers that run today (frontend, backend, worker, PostgreSQL, Redis, Mailpit) and the backend modules
are in [ARCHITECTURE.md section 2.5a](docs/ARCHITECTURE.md#25a-running-system-as-implemented-m7); the CI/CD
pipeline diagram is in [docs/CICD_PIPELINE.md](docs/CICD_PIPELINE.md). More diagrams (checkout, imports,
AI/MCP, GitOps, incidents) are in [Architecture](docs/ARCHITECTURE.md); GitOps and AWS diagrams are planned designs.

## Technology Stack

| Layer | Technologies |
|---|---|
| Frontend | Next.js, React, TypeScript (strict), Tailwind CSS, shadcn/ui |
| Backend | Python 3.13, uv, FastAPI, Pydantic, SQLAlchemy, Alembic, PostgreSQL, Redis |
| AI | LangGraph, MCP, provider-independent LLM interface, deterministic mock provider |
| Quality | Ruff, mypy, pytest, ESLint, Prettier |
| DevOps | Docker, Docker Compose, GitHub Actions, Gitleaks, Dependabot, pip-audit, npm audit, Trivy |
| Platform (planned, M8 and M9) | kind, Helm, Argo CD, Terraform |
| Observability | Structured JSON logs (implemented); Prometheus, Grafana, OpenTelemetry (planned, M8) |
| Cloud (deferred) | AWS: IAM, VPC, ECR, RDS, S3, CloudFront, CloudWatch, Secrets Manager; compute platform chosen after a cost review |

Technologies are introduced milestone by milestone, never ahead of need.

## Local First, Cloud When Approved

Everything runs locally at zero cloud cost with demo data and a mock AI
provider ([ADR-0006](docs/adr/0006-local-first-incremental-cloud.md)).
Containers arrive progressively: basic Docker images in M1, Compose services
added through M5, production-hardened images in M7, and a local Kubernetes
cluster (kind) with Helm and Argo CD in M8
([ADR-0008](docs/adr/0008-docker-and-kubernetes-adoption.md)).

AWS staging and demo environments come later and only after a documented
cost estimate and explicit approval. The AWS compute platform (EC2, ECS or
EKS) is deliberately undecided until that review. The same immutable images
are promoted across environments; differences are configuration only.

## Delivery Plan

| Track | Scope | Target |
|---|---|---|
| **Essential** (Tier 1) | Secure storefront and back office, simulated checkout, internal SDK, Gatekeeper, grounded AI assistant, containers, CI with scanning, security review | Portfolio release `v0.1.0-portfolio`, about 8 weeks |
| **Advanced** (Tier 2) | Imports and background jobs, mature CI/CD, Kubernetes and GitOps, observability, cost-approved AWS staging, DevOps AI | Later releases |
| **Optional** (Tier 3) | MFA, session management, price synchronization, circuit breakers, real-provider AI evaluation, advanced commerce features | As time permits |

Milestones M0 to M11, the 125-task backlog and estimates are in the
[Roadmap](docs/ROADMAP.md).

## Repository Structure

```
frontend/         Next.js application (M1)
backend/          FastAPI modular monolith, internal SDK, platform components (M1)
infrastructure/   Terraform (M9)
deployment/       Docker, Kubernetes and Helm (M1, M8)
monitoring/       Dashboards and alert rules as code (M8)
tests/            End-to-end (Playwright, `tests/e2e/`), performance and AI evaluation suites
scripts/          Launch, smoke test, gates and documentation validator
docs/             PRD, architecture, roadmap, security, development guide, ADRs
.claude/          Claude Code project rules
.vscode/          Shared editor settings and extension recommendations
```

## Getting Started

The quick start is above. For native development: Git, [uv](https://docs.astral.sh/uv/), Node.js 26 LTS and
optionally Docker Desktop. The [Development Guide](docs/DEVELOPMENT.md) has the
full setup, the Compose modes (`dev`, `test`, `e2e`, `perf`), every check command and troubleshooting.

```bash
scripts/up.sh dev                                         # PostgreSQL, Redis and Mailpit in Docker
cd backend && uv sync --locked && uv run python -m app    # API on http://127.0.0.1:8000
cd frontend && npm ci && npm run dev                      # UI on http://127.0.0.1:3000
python3 scripts/validate_docs.py --strict                 # documentation consistency checks
```

## Security and Cost Principles

- Simulated payments only; no real card data is ever collected or stored.
- Cookie-based server-side sessions with CSRF protection, Argon2id password
  hashing and server-side authorization
  ([ADR-0004](docs/adr/0004-cookie-sessions-and-csrf.md)).
- Money as integer cents in USD ([ADR-0005](docs/adr/0005-integer-cents-usd.md)).
- No secrets in the repository; scanning for secrets, dependencies and images.
- AI never receives database credentials or customer personal data; its
  tools are read-only and authorized on the server.
- No cloud resource, paid API or public deployment without explicit approval.

See [Security](docs/SECURITY.md) for the threat model and how to report a
vulnerability privately.

## Documentation

| Document | Purpose |
|---|---|
| [Product Requirements](docs/PRD.md) | Scope, requirements and acceptance criteria |
| [Architecture](docs/ARCHITECTURE.md) | System design and diagrams |
| [Roadmap](docs/ROADMAP.md) | Milestones, delivery tiers, backlog and estimates |
| [Decisions](docs/DECISIONS.md) | Index of Architecture Decision Records |
| [Security](docs/SECURITY.md) | Security baseline, threat model, incident response |
| [Development Guide](docs/DEVELOPMENT.md) | Setup, commands and workflow |
| [Contributing](CONTRIBUTING.md) | Branches, commits, reviews and Definition of Done |

## Contributing

Work follows Jira tasks, short-lived branches and Conventional Commits; every
change is reviewed by the project owner, including AI-assisted work. See
[CONTRIBUTING.md](CONTRIBUTING.md).

## License

Released under the [MIT License](LICENSE).
