# eShop_AI — System Architecture

| Field | Value |
|---|---|
| Document | System Architecture |
| Version | 0.1 — Draft |
| Status | Approved by the project owner (2026-11-28, M0 exit); changes through pull requests |
| Jira | SHOP-003 |
| Milestone | M0 — Project Initialization |
| Last updated | 2026-11-25 |
| Related | [PRD](PRD.md) v0.3 · [Roadmap](ROADMAP.md) v0.2 · [Decisions](DECISIONS.md) · [Security](SECURITY.md) |

> **Implementation status (2026-12-30, M8):** the modular monolith, the frontend, the worker, the
> internal SDK, the Gatekeeper, the assistant (deterministic mock provider) and the local Docker
> Compose stack are implemented; sections 2.5a, 10.4, 10.5 and 10.6 describe what runs today.
> M8 is complete: a local kind cluster exists (SHOP-085, ADR-0027), and the Helm charts run in it
> (SHOP-086, section 10.5a). Argo CD deploys them from Git
> (SHOP-087, section 10.5b). The monitoring stack watches over it
> (SHOP-089, section 10.5c). The owner accepted M8 on 2026-12-30 with documented limitations (ROADMAP, M8 acceptance record). AWS and the DevOps AI assistant are **planned**. Individual sections carry their own status. Requirements are specified in the PRD
> and are referenced by ID rather than repeated here.

## Status Legend

Every component and decision carries one of these statuses:

| Status | Meaning |
|---|---|
| **Implemented** | Built and verified in the repository. |
| **Approved** | Decided by the project owner or an accepted ADR; to be implemented as planned. |
| **Proposed** | Recommended design; confirmed or adjusted in the task listed. |
| **Deferred** | Intentionally undecided; resolved by the PRD unresolved decision (UD-nn) and task listed. |

Diagram colours: green = approved, blue = proposed, grey dashed = deferred.

---

## 1. System Overview

eShop_AI is a cloud-native electronics e-commerce application built as a
**non-commercial portfolio project**. All payments are simulated, prices
are USD integer cents and all customer data is synthetic.

| Characteristic | Decision | Status |
|---|---|---|
| Repository | Monorepo: frontend, backend, infrastructure, deployment and docs | Approved ([ADR-0001](adr/0001-monorepo-and-modular-monolith.md)) |
| Backend style | FastAPI modular monolith with explicit module boundaries | Approved ([ADR-0001](adr/0001-monorepo-and-modular-monolith.md)) |
| AI placement | AI as a backend domain module; no separate AI service | Approved ([ADR-0002](adr/0002-ai-inside-backend.md)) |
| External access | Internal SDK with typed, mockable provider interfaces | Approved ([ADR-0003](adr/0003-internal-sdk-and-provider-abstraction.md)) |
| Authentication | Server-side cookie sessions with CSRF protection | Approved ([ADR-0004](adr/0004-cookie-sessions-and-csrf.md)) |
| Money | Integer cents, USD only | Approved ([ADR-0005](adr/0005-integer-cents-usd.md)) |
| Environments | Local-first; incremental, cost-approved AWS adoption | Approved ([ADR-0006](adr/0006-local-first-incremental-cloud.md)) |
| Database | PostgreSQL as the system of record | Approved ([ADR-0007](adr/0007-postgresql-primary-database.md)) |
| Containers | Docker from M1; Kubernetes locally with kind from M8 | Approved ([ADR-0008](adr/0008-docker-and-kubernetes-adoption.md)) |
| AWS platform | ECS, EKS or EC2-based | Deferred (UD-01, SHOP-093) |

**Architectural boundaries:**

1. **Frontend ↔ backend:** HTTP JSON API under `/api/v1`, described by
   OpenAPI. The frontend holds no business rules that the backend does not
   enforce.
2. **Module ↔ module:** modules call each other only through public
   service interfaces; no shared repositories or cross-module ORM access.
3. **Backend ↔ outside world:** every external call goes through
   `backend/app/integrations/` and is governed by Gatekeeper.
4. **Application ↔ AI:** models never touch the database or
   infrastructure; they request data through read-only, authorized tools.
5. **Local ↔ cloud:** identical container images; differences are
   configuration only; cloud resources require explicit approval.

## 2. Architecture Diagrams

### 2.1 System Context

```mermaid
flowchart LR
  classDef approved fill:#dcfce7,stroke:#15803d,color:#052e16
  classDef proposed fill:#dbeafe,stroke:#1d4ed8,color:#0f172a
  classDef deferred fill:#f1f5f9,stroke:#64748b,color:#0f172a,stroke-dasharray:5 5
  classDef person fill:#fef9c3,stroke:#a16207,color:#0f172a

  shopper(["Guest or customer"]):::person
  staff(["Administrator or staff"]):::person
  ops(["DevOps operator"]):::person
  eshop["eShop_AI<br/>storefront, back office, AI assistants"]:::approved
  data["Authorized product data sources<br/>UD-03"]:::deferred
  llm["LLM providers<br/>mock by default, UD-06"]:::deferred
  github["GitHub<br/>repository and Actions"]:::approved
  jira["Jira<br/>incident drafts, M11"]:::proposed
  aws["AWS<br/>cost-approved only, UD-01"]:::deferred
  mail["Local mail catcher<br/>Mailpit, ADR-0019"]:::approved

  shopper -->|"browse, simulated purchase"| eshop
  staff -->|"catalog, inventory, orders"| eshop
  ops -->|"incident triage"| eshop
  eshop -->|"import specifications and prices"| data
  eshop -->|"prompts without personal data"| llm
  eshop -->|"read-only CI data"| github
  eshop -->|"drafts, submission needs approval"| jira
  eshop -->|"notifications"| mail
  github -->|"build and deploy, approval gates"| aws
```

### 2.2 Container Architecture

```mermaid
flowchart TB
  classDef approved fill:#dcfce7,stroke:#15803d,color:#052e16
  classDef proposed fill:#dbeafe,stroke:#1d4ed8,color:#0f172a
  classDef deferred fill:#f1f5f9,stroke:#64748b,color:#0f172a,stroke-dasharray:5 5

  browser["Web browser"]
  subgraph units["eShop_AI deployable units"]
    fe["Frontend<br/>Next.js server and client"]:::approved
    api["Backend API<br/>FastAPI modular monolith"]:::approved
    worker["Worker process<br/>same backend codebase, M5"]:::approved
    pg[("PostgreSQL<br/>system of record")]:::approved
    redis[("Redis<br/>sessions, rate limits, quotas,<br/>assistant state (ADR-0012)")]:::approved
    obj[("Image storage<br/>local volume (ADR-0018); cloud UD-09")]:::approved
  end
  ext["External providers<br/>LLM, data sources, Jira"]:::deferred

  browser -->|"HTTPS"| fe
  browser -->|"/api/v1 through same-origin routing"| api
  fe -->|"/api/v1 server-side requests"| api
  api --> pg
  api --> redis
  api --> obj
  worker --> pg
  worker --> redis
  worker --> obj
  api -->|"integration layer only"| ext
  worker -->|"integration layer only"| ext
```

### 2.3 Backend Component Architecture

Package layers (arrows mean *depends on*):

```mermaid
flowchart TB
  classDef approved fill:#dcfce7,stroke:#15803d,color:#052e16
  classDef proposed fill:#dbeafe,stroke:#1d4ed8,color:#0f172a

  boot["main.py and bootstrap<br/>composition root"]:::approved
  api["api/<br/>routers assembly, dependencies, middleware, errors"]:::approved
  modules["modules/<br/>auth, users, catalog, inventory, cart,<br/>orders, payments, admin, imports, notifications, ai"]:::approved
  integ["integrations/<br/>http, product_data, storage, llm, aws, jira, mcp"]:::approved
  platform["platform/<br/>gatekeeper, jobs, scheduler, audit, flags,<br/>notifications, resilience, watchdog"]:::approved
  db["database/<br/>PostgreSQL sessions, Redis client, migrations"]:::approved
  core["core/<br/>config, logging, errors, security primitives"]:::approved

  entry["worker.py, mcp_server/, manage.py, seed.py<br/>other entry points"]:::approved
  health["worker_health.py<br/>container health check, standard library only"]:::approved

  boot --> api
  boot --> integ
  entry --> boot
  entry --> modules
  entry --> health
  health -->|"one constant"| core
  api --> modules
  api --> platform
  modules --> integ
  modules --> platform
  modules --> db
  integ --> platform
  integ --> db
  platform --> db
  db --> core
```

Domain module dependencies (arrows mean *calls the public service of*):

```mermaid
flowchart LR
  classDef approved fill:#dcfce7,stroke:#15803d,color:#052e16

  auth["auth"]:::approved --> users["users"]:::approved
  cart["cart"]:::approved --> catalog["catalog"]:::approved
  cart --> inventory["inventory"]:::approved
  cart --> auth
  catalog --> inventory
  orders["orders"]:::approved --> cart
  orders --> catalog
  orders --> inventory
  orders --> payments["payments (simulated)"]:::approved
  orders --> users
  orders --> auth
  admin["admin"]:::approved --> catalog
  admin --> inventory
  admin --> orders
  admin --> users
  admin --> auth
  imports["imports"]:::approved --> catalog
  imports --> auth
  imports -.->|"audit action constants"| admin
  notifications["notifications"]:::approved --> auth
  ai["ai"]:::approved --> catalog
  ai --> inventory
  ai --> auth
```

The arrows to `auth` are the request dependencies a router needs (`CurrentSession`,
`RequireCustomer`, `require_permission`); `users`, `inventory` and `payments` call no module.

### 2.4 Frontend Architecture

```mermaid
flowchart TB
  classDef approved fill:#dcfce7,stroke:#15803d,color:#052e16
  classDef deferred fill:#f1f5f9,stroke:#64748b,color:#0f172a,stroke-dasharray:5 5

  subgraph app["src/app (App Router route groups)"]
    sf["(storefront)<br/>home, category, product, search, compare, cart, checkout"]:::approved
    authg["(auth)<br/>sign in, register"]:::approved
    acct["(account)<br/>profile, orders, wishlist, addresses"]:::approved
    adm["(admin)<br/>dashboard, catalog, inventory, orders, imports, audit"]:::approved
  end
  subgraph features["src/components and src/lib, by area"]
    feat["catalog, search, product, compare, cart, checkout,<br/>orders, account, assistant, admin"]:::approved
  end
  subgraph shared["Shared"]
    ui["components/ui<br/>shadcn/ui primitives"]:::approved
    client["lib/api<br/>typed client, generated types"]:::approved
    fmt["lib/format<br/>USD formatter from cents"]:::approved
  end
  mw["proxy.ts<br/>CSP nonce and UX route gating only"]:::approved
  backend["Backend /api/v1"]:::approved
  hosting["Cloud hosting model<br/>UD-02"]:::deferred

  app --> features
  features --> ui
  features --> client
  features --> fmt
  mw --> app
  client -->|"OpenAPI-typed requests"| backend
  app -.-> hosting
```

### 2.5 Local Docker Architecture

```mermaid
flowchart LR
  classDef approved fill:#dcfce7,stroke:#15803d,color:#052e16
  classDef proposed fill:#dbeafe,stroke:#1d4ed8,color:#0f172a
  classDef deferred fill:#f1f5f9,stroke:#64748b,color:#0f172a,stroke-dasharray:5 5

  dev["Developer browser"]
  subgraph compose["Docker Compose, ports bound to 127.0.0.1"]
    fe["frontend<br/>M1"]:::approved
    api["backend<br/>M1"]:::approved
    pg[("postgres<br/>M2")]:::approved
    redis[("redis<br/>M3")]:::approved
    worker["worker<br/>M5"]:::approved
    mail["mail catcher (Mailpit)<br/>ADR-0019"]:::approved
  end
  vols[("named volumes<br/>local data, git-ignored")]
  envf[".env file<br/>git-ignored"]

  dev -->|"localhost"| fe
  fe --> api
  api --> pg
  api --> redis
  worker --> pg
  worker --> redis
  worker --> mail
  pg --- vols
  envf -.-> api
  envf -.-> worker
```

Monitoring (M8) runs only in the local kind cluster (section 10.5c), not in Docker Compose.

### 2.5a Running System as Implemented (M7)

What `scripts/up.sh --seed` starts today (Docker Compose project `eshop`, ports bound to `127.0.0.1`,
hardened images: non-root, read-only root file system, all capabilities dropped). Nothing here is
deployed to a cloud account. The same images also run in the local kind cluster with the Helm charts (ADR-0027, section 10.5a),
with monitoring beside it (section 10.5c). AWS is planned.

```mermaid
flowchart LR
  user(["Browser"]) -->|"127.0.0.1:3000"| fe["frontend<br/>Next.js, same-origin /api/v1 proxy"]
  fe -->|"/api/v1, cookie session + CSRF"| api

  subgraph compose["Docker Compose stack (local only)"]
    subgraph backend["backend image (one codebase, two processes)"]
      api["backend API<br/>FastAPI modular monolith"]
      worker["worker<br/>job runner, schedules, DLQ"]
    end
    migrate["migrate<br/>one-shot, migration role"] --> pg
    api --> pg[("postgres<br/>system of record")]
    api --> redis[("redis<br/>sessions, rate limits,<br/>quotas, assistant state")]
    worker --> pg
    worker --> redis
    worker -->|"SMTP"| mail["mailpit<br/>dev mail catcher (profile mail)"]
    media[("media volume<br/>local image storage")] -.-> api
    media -.-> worker
  end

  api --- modules["backend modules<br/>auth, users, catalog, inventory, cart, orders,<br/>payments (simulated), imports, notifications,<br/>admin, ai (assistant, MCP tools, mock provider)"]
  api --> sdk["internal SDK + Gatekeeper<br/>(app/integrations, app/platform)"]
  sdk -->|"mock by default,<br/>real adapters disabled"| ext["LLM, product data, Jira<br/>(not called)"]
```

The CI/CD pipeline that builds, tests, scans and (on a version tag) publishes the images is in
[CICD_PIPELINE.md](CICD_PIPELINE.md) and section 2.7.

### 2.6 Proposed AWS Architecture (Deferred)

One generic shape covers all options in section 11; the compute layer and
optional services are decided in M9 (UD-01, UD-02, UD-09).

```mermaid
flowchart TB
  classDef approved fill:#dcfce7,stroke:#15803d,color:#052e16
  classDef deferred fill:#f1f5f9,stroke:#64748b,color:#0f172a,stroke-dasharray:5 5

  users["Users"]
  subgraph edgeLayer["Edge"]
    cf["CloudFront<br/>optional, UD-02"]:::deferred
  end
  subgraph vpc["VPC"]
    subgraph public["Public subnets"]
      entry["Entry point<br/>load balancer or instance, per UD-01"]:::deferred
    end
    subgraph private["Private subnets where cost allows"]
      compute["Compute per UD-01<br/>EC2, ECS or EKS"]:::deferred
      rds[("RDS PostgreSQL<br/>optional vs container")]:::deferred
    end
  end
  ecr["ECR or approved registry"]:::deferred
  secrets["Secrets Manager or SSM Parameter Store"]:::deferred
  cw["CloudWatch logs, metrics, alarms"]:::deferred
  s3["S3<br/>images, Terraform state"]:::deferred
  gha["GitHub Actions<br/>OIDC, approval gates"]:::approved

  users --> cf
  users --> entry
  cf --> entry
  entry --> compute
  compute --> rds
  compute --> secrets
  compute --> cw
  compute --> s3
  gha --> ecr
  ecr --> compute
```

### 2.7 CI/CD Pipeline

```mermaid
flowchart LR
  classDef approved fill:#dcfce7,stroke:#15803d,color:#052e16
  classDef proposed fill:#dbeafe,stroke:#1d4ed8,color:#0f172a
  classDef deferred fill:#f1f5f9,stroke:#64748b,color:#0f172a,stroke-dasharray:5 5

  pr["Pull request"]:::approved --> quality["Lint, format,<br/>type checks"]:::approved
  quality --> tests["Unit and integration<br/>tests"]:::approved
  tests --> scans["Gitleaks, pip-audit,<br/>npm audit, M1"]:::approved
  scans --> build["Build images<br/>M1 basic"]:::approved
  build --> trivy["Trivy scan<br/>blocking from M7"]:::approved
  trivy --> e2e["E2E on Compose<br/>M7"]:::approved
  e2e --> review{"Review and<br/>required checks"}:::approved
  review -->|"merge to main,<br/>then a version tag"| publish["Publish image<br/>version tags only, GHCR (ADR-0025)"]:::approved
  review -->|"merge to main"| localimg["Build, scan and load<br/>ARM64 image locally, M8"]:::approved
  localimg --> deploycfg["Update deployment config<br/>kind, by hand in a pull request, M8"]:::approved
  publish --> cloudcfg["Update deployment config<br/>cloud, M10"]:::deferred
```

### 2.8 GitOps Deployment Flow

```mermaid
sequenceDiagram
  autonumber
  actor Dev as Developer
  participant GH as GitHub main
  participant CI as GitHub Actions
  participant REG as Container registry
  participant CFG as Deployment config in Git
  participant ARGO as Argo CD
  participant K8S as Kubernetes cluster
  Note over ARGO,K8S: Approved for kind (M8, ADR-0027), where a script loads the images and the tag is set by hand (section 10.5b). Cloud use depends on UD-01.
  Dev->>GH: Merge pull request
  GH->>CI: Run main pipeline
  CI->>REG: Push image tagged with commit SHA
  CI->>CFG: Open pull request pinning the new image digest for staging
  Dev->>CFG: Review and merge (approval)
  ARGO->>CFG: Detect change
  ARGO->>K8S: Sync Helm release to the pinned digest
  K8S-->>ARGO: Health and sync status
  alt Release unhealthy
    Dev->>CFG: Revert the pin commit
    ARGO->>K8S: Sync previous digest (rollback)
  end
  Dev->>CFG: Promote the same digest to production values (approval)
```

### 2.9 Customer Checkout Sequence

```mermaid
sequenceDiagram
  autonumber
  actor C as Customer
  participant FE as Frontend
  participant API as Orders router
  participant ORD as Orders service
  participant INV as Inventory service
  participant PAY as Payment simulator
  participant DB as PostgreSQL
  Note over ORD,DB: Status: approved design (FR-CHK-007), implemented in M3 (SHOP-037)
  C->>FE: Confirm order and choose simulated outcome
  FE->>API: POST /api/v1/orders with Idempotency-Key and CSRF token
  API->>API: Authenticate session, verify CSRF token and Origin
  API->>ORD: place_order(customer, cart, address, outcome)
  ORD->>DB: Find order by customer and idempotency key
  alt Key already used
    ORD-->>API: Return the existing order
  else New request
    ORD->>DB: BEGIN transaction
    ORD->>DB: Lock the cart row, then load its lines and current catalog prices
    ORD->>INV: Lock stock rows in product ID order
    INV->>DB: SELECT stock FOR UPDATE
    alt Insufficient stock
      ORD->>DB: ROLLBACK
      ORD-->>API: Conflict problem (out_of_stock)
    else Stock available
      ORD->>PAY: authorize(total_cents, outcome)
      PAY-->>ORD: approved or declined (deterministic, in-process)
      alt Approved
        ORD->>INV: Decrement stock and record movements
        ORD->>DB: Insert paid order, items with price snapshots, payment record
        ORD->>DB: Clear cart
      else Declined
        ORD->>DB: Insert payment_failed order and payment record, stock unchanged
      end
      ORD->>DB: Record audit and status events, COMMIT
      ORD-->>API: Order result
    end
  end
  API-->>FE: 201 Created or problem response
```

### 2.10 Product Import Sequence

```mermaid
sequenceDiagram
  autonumber
  actor M as Catalog manager
  participant API as Imports router
  participant IMP as Catalog import service
  participant SRC as Product data adapter
  participant Q as Job queue (UD-04)
  participant W as Worker
  participant GK as Gatekeeper
  participant AUD as Audit service
  Note over API,W: Status: implemented, M5 (SHOP-052, SHOP-055). External sources are ADV, off.
  M->>API: Upload CSV or JSON with dry_run=true
  API->>IMP: Validate file
  IMP->>SRC: Parse and validate rows (no writes)
  IMP-->>M: Row errors and probable duplicates
  M->>API: Confirm import
  API->>IMP: Create import job
  IMP->>AUD: Record import requested
  IMP->>Q: Enqueue job with idempotency key
  Q->>W: Deliver job
  opt External source (ADV)
    W->>GK: Check provider quota
    GK-->>W: Allowed, or denied with retry time
    W->>SRC: Fetch records through shared HTTP client
  end
  loop Each batch in its own transaction
    W->>IMP: Upsert by source and external ID, flag duplicates, record price history
  end
  alt Transient failure
    W->>Q: Retry with bounded exponential back-off
  else Retries exhausted
    W->>Q: Move job to dead-letter queue
  end
  W->>AUD: Record outcome and counts
```

### 2.11 AI Assistant and MCP Sequence

```mermaid
sequenceDiagram
  autonumber
  actor U as Shopper
  participant FE as Assistant UI
  participant API as Assistant router
  participant GK as Gatekeeper
  participant G as Shopping graph (LangGraph)
  participant LLM as LLM port (mock default)
  participant T as MCP catalog tools (read-only)
  participant SVC as Catalog and inventory services
  Note over G,T: Status: approved approach, M6 (SHOP-065 to SHOP-069)
  U->>FE: Asks for a video-editing laptop under 1,500 USD
  FE->>API: POST /api/v1/assistant/messages
  API->>GK: Check request rate and token budget
  GK-->>API: Allowed
  API->>G: Run with limits (tool calls, tokens, timeout)
  G->>LLM: Extract structured intent
  LLM-->>G: Intent JSON
  G->>G: Validate intent schema
  G->>T: catalog.search_products(validated filters)
  T->>SVC: Query with the caller's permissions
  SVC-->>T: Products with availability categories
  T-->>G: Tool result, treated as untrusted data
  G->>G: Deterministic filtering and ranking within budget
  G->>LLM: Explain trade-offs for ranked product IDs
  LLM-->>G: Explanation with product references
  G->>G: Validate output and drop unknown product IDs
  G-->>API: Answer and product IDs
  API->>GK: Record token usage
  API-->>FE: Response
  FE->>FE: Render product cards from live catalog data
```

### 2.12 Incident Detection and Notification Flow

```mermaid
flowchart LR
  classDef approved fill:#dcfce7,stroke:#15803d,color:#052e16
  classDef proposed fill:#dbeafe,stroke:#1d4ed8,color:#0f172a
  classDef deferred fill:#f1f5f9,stroke:#64748b,color:#0f172a,stroke-dasharray:5 5

  apps["Backend, worker, frontend<br/>logs, metrics, traces"]:::approved
  wd["Watchdog<br/>dependency health, queue and DLQ depth, M8"]:::approved
  collect["Prometheus and OpenTelemetry Collector<br/>local cluster, M8"]:::approved
  cw["CloudWatch metrics and alarms, M10"]:::proposed
  rules["Alert rules as code"]:::approved
  alert["Alertmanager<br/>local mail, M8"]:::approved
  notify["Notification manager<br/>in-app and local mail, ADV"]:::proposed
  opsai["DevOps AI assistant<br/>read-only, M11"]:::proposed
  report["Summary, incident report,<br/>remediation suggestions, Jira draft"]:::proposed
  human{"Operator review"}
  jira["Submit Jira incident"]:::deferred
  fix["Manual remediation"]

  apps --> collect
  apps -.-> cw
  cw -.-> notify
  wd --> collect
  collect --> rules
  rules -->|"threshold breached"| alert
  alert --> notify
  alert --> opsai
  opsai --> report
  report --> human
  human -->|"approve"| jira
  human -->|"act"| fix
```

## 3. Backend Architecture

### 3.1 Package Layout

Status: **Approved** layout (SHOP-003). Implemented in SHOP-010:
`main.py`, `__main__.py` (Uvicorn entry point with the graceful-shutdown
timeout), `api/router.py`, `core/settings.py` and the package skeleton.
`bootstrap.py` (composition root) was added in SHOP-023 with the database
engine; `database/` (declarative base with a constraint naming convention,
engine, sessions, URLs) and `backend/migrations/` (Alembic) are implemented.

```
backend/
  app/
    main.py            application factory and lifespan
    bootstrap.py       composition root: builds and wires shared components
    worker.py          worker entry point (implemented, SHOP-052): `python -m app.worker`
    watchdog/          the Watchdog, a process of its own (SHOP-090): `python -m app.watchdog`
    handlers.py        composition root for job handlers and schedules (SHOP-052)
    api/               router assembly (/api/v1), shared dependencies,
                       middleware, exception handlers, OpenAPI settings
    core/              settings, logging, error types, security primitives,
                       telemetry facade (section 5.2)
    database/          PostgreSQL engine and sessions, Redis client,
                       declarative base, Alembic environment
    modules/
      <module>/        router.py, schemas.py, service.py, repository.py,
                       models.py, errors.py (only the files a module needs)
    integrations/      internal SDK (section 4)
    platform/          platform components (section 5)
  migrations/          Alembic revisions
  tests/               unit/, integration/, api/
```

### 3.2 Dependency Rules

A package may import only from the packages listed for it. The rules form
a directed acyclic graph and are enforced by import-linter
(`uv run lint-imports`, configured in `backend/pyproject.toml`, SHOP-011),
which runs in CI from SHOP-017.

| Package | May depend on |
|---|---|
| core | (none) |
| database | core |
| platform | database, core |
| integrations | platform, database, core |
| modules | integrations, platform, database, core |
| api | modules, platform, database, core |
| bootstrap | api, modules, integrations, platform, database, core |

- `platform` never imports `integrations` or `modules`. Where a platform
  component needs something from them (for example Watchdog health checks
  or notification channels), the composition root registers it through an
  interface (dependency inversion).
- Modules never import `api`. Routers live inside each module and are
  assembled by `api/`.
- The entry points next to the packages (`main.py`, `worker.py`, `manage.py`, `seed.py`,
  `mcp_server/`, `bootstrap*.py`, `handlers.py`, `model_registry.py`) may use every layer; `core`
  may import none of them (its own contract, because the layers contract only sees packages).
- `worker_health.py` is the container health check. It imports the standard library and one
  constant of `core` (`core/worker_heartbeat.py`), so it starts in about 0.1 s; a contract keeps
  settings, database, Redis, modules and platform out of it.

### 3.3 Domain Modules

| Module | Responsibility | Owns data | Calls modules |
|---|---|---|---|
| auth | Implemented (SHOP-031, SHOP-040): registration, sign-in/out, sessions (customer and staff kinds), CSRF tokens, password policy and hashing, `require_permission` authorization | sessions (Redis, ADR-0012); per-request credential-version check against `users` | users |
| users | Accounts implemented (SHOP-031); profile and saved addresses implemented (SHOP-038, `AddressBook`; the `/me` routes live in `app.api.profile` because users may not import auth); back-office role assignments implemented (SHOP-040, `UserRoles`) | users, roles, user_roles, addresses | (none) |
| catalog | Categories, brands, attribute schemas, products, specifications, images, demo reviews, search and facets, back-office administration; (SHOP-055) price history and the public import interface `CatalogImportWriter` (plan without writing, idempotent upsert by source and external ID, GTIN then brand + MPN duplicate rules). Every price change of an existing product, by an administrator, an import, a price sync, an approval or a demo re-seed, goes through `price_changes.record_price_change`, which adds one `price_history` row, stamped by the database clock, in the same transaction; import, sync and approval share `price_changes.change_price` (list price kept valid), and refuse to reprice archived products; price sync and approval lock the product before its approval rows | categories, brands, products, specs, images, product_reviews, price_history | inventory |
| imports | Implemented (SHOP-055): CSV and JSON upload with streamed size limit and type checks, dry run (row errors, duplicate report, nothing written; the same row verdict as the job), confirmation that enqueues the `import_products` job, the job handler (per-batch transactions, counts, per-row errors, `partially_succeeded`), history, error export (CSV with formula neutralization), retry as a linked attempt; (SHOP-061) probable duplicates (pg_trgm title similarity, same brand and category, other sources only) are held in the `import_duplicate_candidates` review queue, never merged, decided by a person and released by a record retry that processes only failed and released rows as a new linked job. Router `/api/v1/admin/imports` with `imports.read`/`imports.write`; mounted by `app.api.router`, handler registered in `app.handlers`. Also (SHOP-056) the job administration API `/api/v1/admin/jobs` (history with status, type and date filters, detail with attempts and redacted payload and error, dead-letter list, retry, discard; permissions `jobs.read`/`jobs.write`, retry of an `import_products` job delegates to the import retry) and the read-only `/api/v1/admin/price-history` (through the public `catalog.PriceHistoryReader`, permission `imports.read`). Uses only the public catalog interface and the audit action constants of admin Price synchronization (SHOP-059): the `price_sync` job (handler in `app.handlers`, schedule `price-sync`, off by default) reprices products in `PRICE_SYNC_PRODUCT_STATUSES` (default `active` only; `draft` opt-in, `archived` refused at start-up; scheduled and manual runs alike) from the seeded `SimulatedPriceSource` (an internal `product_data` adapter: deterministic per seed and slot, labelled simulated, no network call, so no Gatekeeper check). A change within `PRICE_SYNC_THRESHOLD_PERCENT` (default 30, exactly 30% applies) is applied through the public `CatalogPriceSync` and writes one `price_history` row (source `simulator`, simulated); a larger one becomes a pending `price_change_approvals` row and the price is not touched. One run is one transaction guarded by the unique `price_sync_runs.slot_start`; a newer proposal or applied change supersedes the pending approval. Approving a change of an archived product is refused. Router `/api/v1/admin/price-sync` (`GET /runs`, `POST /runs` run now, `GET /approvals`, `POST /approvals/{id}/approve` and `/reject`; `imports.read` / `imports.write`; each write audited once). Frontend `/admin/price-sync` | import_files, import_jobs, import_job_errors, price_sync_runs, price_change_approvals, import_duplicate_candidates | auth, catalog, admin (audit action constants only) |
| inventory | Stock levels, availability categories and (SHOP-037, SHOP-038) the movement ledger with `lock_and_check` / `decrement_for_order` / `restock_for_order` for checkout and cancellation; low-stock thresholds; (SHOP-043) `StockAdministration`, the only exit for exact counts, used by the back office | inventory_items, inventory_movements | (none) |
| cart | Implemented (SHOP-036): guest and customer carts, wishlist, cart merge on sign-in (through the auth sign-in hook, registered in `app.bootstrap`; auth never imports cart), server-side totals | carts, cart_items, wishlist_items | auth, catalog, inventory |
| orders | Implemented (SHOP-037, SHOP-038): checkout in one transaction with idempotency, order state machine, history, simulated tracking timeline, customer cancellation with restock | orders, order_items, order_status_events | auth, cart, catalog, inventory, payments, users |
| payments | Implemented (SHOP-037): deterministic payment simulator behind the `PaymentAuthorizer` port, payment records for every attempt | simulated_payments | (none) |
| admin | Implemented (SHOP-040, SHOP-041, SHOP-042, SHOP-043, SHOP-044): `/api/v1/admin` router, role management (grant, revoke, last-administrator rule), audit search, product and category administration (`CatalogAdministration` records the audit entry and commits; the catalog module's `ProductAdministration` and `CategoryAdministration` never commit) and inventory administration (overview, adjustments, movement history, thresholds), order search and transitions and customer management (SHOP-044); later dashboard use cases. Every route declares a permission; every write is mapped to an audit action | (none) | auth, catalog, inventory, orders, users |
| notifications | Implemented (SHOP-057): the signed-in user's in-app inbox (`GET /me/notifications`, mark as read), own entries only. Creating and sending notifications is the platform component `platform/notifications`, which modules call directly, so no module depends on this one | (none; reads its table through the platform component) | auth |
| ai | Shopping assistant, later DevOps assistant, MCP tool definitions, evaluation hooks | assistant session state | auth, catalog, inventory |

The module call graph (section 2.3) is acyclic. Product imports live in their own
`imports` module (SHOP-055): it validates files and runs the job, but writes catalog data only
through `CatalogImportWriter`, so no module touches another's tables. import-linter contracts
keep `imports` on the public catalog interface (and admin's audit constants) and forbid any
module from depending on `imports` or `notifications`; only the composition root (`app.api.router`,
`app.handlers`, `app.model_registry`) wires it. Import execution uses `platform` jobs.

The "Calls modules" column is the allow-table of the import rules. For each module one contract in
`backend/pyproject.toml` forbids every module the column does not name (indirect imports through
an allowed module are fine; narrower contracts keep allowed calls on public interfaces).
`backend/tests/unit/test_import_contracts.py` reads this table, fails when a disallowed pair has no
whole-package contract without exceptions, and pins every contract so that removing or changing
one fails the build until the test is changed too.

### 3.4 API Boundaries

- Each module exposes a **public service interface** (its `service.py`
  functions or classes re-exported from the module package). Everything
  else is private to the module.
- Routers call only their own module's services. Cross-module work is done
  by the calling module's service invoking another module's public service.
- A module's tables are read and written only by that module's
  repositories. Read-heavy cross-module views (for example availability on
  listings) use batched public service calls, not cross-module joins in
  repositories. One documented exception: catalog listing and search
  queries join the public, read-only availability selectable that
  `inventory` exposes, so they can filter, sort and facet by availability
  ([ADR-0011](adr/0011-postgresql-search-and-data-access.md)).

### 3.5 Repositories

- Repositories are concrete SQLAlchemy classes per module. Business logic
  depends on them directly; no generic repository base or unit-of-work
  framework is introduced.
- A `Protocol` interface is added only where a fake is genuinely useful
  for unit tests. Integration tests use real PostgreSQL.
- Repositories never commit; transaction control belongs to services
  (section 3.7).

### 3.6 Dependency Injection

- **Composition root:** during application start-up (`lifespan`),
  `bootstrap.py` creates long-lived components: settings, database engine,
  Redis client, shared HTTP client, provider adapters selected by
  configuration and feature flags, and platform components. They are
  stored on the application state and closed on shutdown.
- **Shutdown of the API (SHOP-086):** Uvicorn closes every idle connection at once when it gets SIGTERM, and a request
  that arrives on one just then is lost. So the API drains first: while the file `DRAIN_FILE` (`/tmp/draining`) exists,
  every answer carries `Connection: close` (`app/api/draining.py`, the outermost middleware: also errors, 304, HEAD and
  streams, which are never cut). Uvicorn ends the connection after the answer and the client drops it from its pool. The
  file is looked for at most four times a second. New connections and the health endpoints are served as before, and
  the metrics port is not affected. The chart creates the file 6 s before SIGTERM: longer than Node keeps an idle
  connection (4 s) and Uvicorn too (5 s). The API removes an old file when it starts, because `/tmp` outlives a
  restart of the container. After SIGTERM, open requests have `SHUTDOWN_TIMEOUT_SECONDS` (20 s); with the 6 s and
  about 5 s for the audit queue and traces this fits the 40 s after which Kubernetes kills the pod.
- **Shutdown of the frontend (SHOP-086):** the same towards its visitors: same file, same 6 s, in the preload
  `frontend/server/drain.cjs`. Node ends an idle connection of a visitor after 5 s by itself. Of the 30 s that Kubernetes
  allows, 24 s remain for open requests. **An assistant answer that takes longer is cut off** (it may take up to 170 s).
- **Remaining gaps of both:** an answer that began before the file existed keeps its connection. If it ends shortly before
  the stop signal, that connection can still break off. Only Kubernetes creates the file: `docker stop`, `docker compose
  stop` and a new container with Compose send the signal at once, so requests on kept connections can be lost there.
- **Request scope:** FastAPI `Depends` functions provide the database
  session, current user and permissions, CSRF validation and services.
- **Worker:** `app/worker.py` (`python -m app.worker`) builds the same database
  and Redis components without FastAPI, so business logic is identical in API
  and worker processes. It runs the claim loop and a schedule tick (every 15 s;
  each worker ticks, the unique slot row lets exactly one fire). SIGTERM or
  SIGINT stop new claims, let the current job finish for up to
  `SHUTDOWN_TIMEOUT_SECONDS`, then release it back to the queue without
  counting the attempt (at most 3 s; if PostgreSQL does not answer, the lease expires instead).
  Health: the job loop (also while a job runs) touches a heartbeat file and the schedule loop touches a second one (`<file>.scheduler`) after each
  successful tick; `python -m app.worker_health` (the Compose healthcheck, standard library only) and
  `python -m app.worker --healthcheck` share one rule (`app/worker_health.py`) and fail when either file is
  older than `WORKER_HEALTH_MAX_AGE_SECONDS`, so a long job stays healthy and a dead scheduler does not.
  `python -m app.worker_health --live` answers another question: would a restart help? It reads a third file
  (`<file>.live`) that carries the time of the last turn of the slower of the two loops. A turn that ends with a
  database error counts, a running job counts for up to an hour, a blocked process or stuck loop does not. No
  turn can wait forever: a claim or a tick is cancelled after 15 s, the recording of an outcome after the length
  of the lease, and then the idle connections are replaced as well. A worker that is idle, busy or just started
  while PostgreSQL is away is therefore unhealthy but alive, and works again when the database returns.
  Use it for a liveness probe, and the command without the option for readiness.
  During a job two separate tasks run (`app/platform/jobs/keepalive.py`). The *beat* needs no database, so a
  long job, a job that holds its own row lock and a job during a database outage all beat on (the check without
  `--live` still fails in an outage, because the schedule tick fails); a blocked process, or a
  job that runs for more than an hour, counts as hung. The *lease renewal* survives database errors and lock
  waits: each call is limited to a third of the lease (at most 10 s), so one lost call is made up for in time
  (`JOB_LEASE_SECONDS` is at least 15); it retries after a second, or at once after a lock wait, and only ever renews a lease that this worker
  and attempt still own. For other containers the same beat is stored every 15 s in `worker_heartbeats`
  (migration `0026`, one row per worker process: `worker_id`, `started_at`, `last_beat_at`, `state` idle, busy or
  stopped, `state_since`). It is the time of the beat, not of the write, so a hung worker goes stale there
  too; `stopped` means a clean shutdown. A starting worker removes rows older than 7 days. Handlers are registered only
  in `app/handlers.py`; `app.platform` never imports modules. Cleanup jobs:
  `cleanup.sessions` removes dangling members of the Redis per-user session index
  (`eshop:user-sessions:<id>`; the session records themselves expire by TTL and no
  PostgreSQL session data exists), and `cleanup.guest_carts` deletes guest carts
  untouched for `GUEST_CART_MAX_AGE_DAYS` (items cascade; customer carts and
  wishlists are never touched). Both are idempotent.
- **Job side-effect idempotency (SHOP-052 closeout, ADR-0016).** The queue is at least once: a
  handler can run again after a crash, a lease expiry or a retry, and a stale execution can still
  run after another worker took the job over. Three mechanisms make the side effects exactly once:
  (1) handlers are idempotent by data (unique keys with `ON CONFLICT`, state checks under row
  locks); (2) **lease fencing**: `hold_lease(session, context)` (`app/platform/jobs/fencing.py`)
  is the first statement of every handler transaction that writes side effects. It takes
  `SELECT ... FOR SHARE` on the job row only while this worker and attempt still own it, otherwise
  raises `LeaseLostError` (the runner then records nothing). The share lock lives until the side
  effects commit, so the reclaim (`FOR UPDATE SKIP LOCKED`), the completion and the lease
  extension cannot interleave: a stale execution can never commit, and a reclaim never overlaps
  a committing batch; (3) per-batch atomic progress (the batch and its counts commit together).
  `succeed`, `fail`, `extend_lease` and `release` also check the attempt number. Guarantees per
  handler, for a crash (a) before the commit, (b) after the commit before the job is marked
  (lease expires, job re-executed), (c) during a retry, (d) with a stale and a new execution:

  | Handler | (a) before commit | (b) after commit, re-executed | (c) retry | (d) stale or concurrent |
  |---|---|---|---|---|
  | `cleanup.sessions` | nothing changed | second run removes nothing more | same | `SREM` is idempotent; live sessions and generation counters are never touched |
  | `cleanup.guest_carts` | batch rolled back | finds nothing older than the cutoff | same | batches use `SKIP LOCKED`, each cart deleted once |
  | `cleanup.import_files` | rolled back | finds nothing | same | one `DELETE`, the second waits and finds nothing |
  | `auth.revoke_user_sessions` | generation unchanged, retried | payload `after_generation`: revokes only while the generation has not advanced, so the session opened with the new password is kept | same | the check and increment run in one `WATCH` transaction: the generation advances once |
  | `send_notification` | row stays `pending`, secrets kept | row is `sent`: nothing is sent | transient error keeps `pending`; sent once on success | row locked (`FOR UPDATE SKIP LOCKED`) for the whole delivery and fenced: no second send, a stale execution sends nothing. Residual: crash after the SMTP reply and before the commit sends the message twice (at least once) |
  | `import_products` | the batch rolls back; earlier batches stay | a finished import (`succeeded`, `partially_succeeded`) returns its stored counts and writes nothing | the run restarts its counts; rows match on `(source, external_id)` so no product, stock row or `price_history` row is duplicated | every batch is fenced and atomic with its counts: a stale execution cannot write; the new one decides. Residual: after a crash mid-run, rows the crashed attempt wrote count as skipped (not created) on the re-run |
  | `price_sync` | whole run rolled back | unique `slot_start`: `already_ran`, one `price_history` row per change | same | second execution waits on the slot row, then `already_ran`; fenced |
  | `ingest_image` | content-addressed object may exist, no row | `already_ingested`: no fetch, no row | same | product row lock plus unique `(product_id, source_url_hash)`: one record; fenced |

  Not covered by a transaction: the SMTP send itself (above) and the Redis session deletion, both
  of which are made safe to repeat rather than atomic.
- No third-party DI container is used.

### 3.7 Transaction Management

- One asynchronous database session per request or job.
- The service method implementing a use case owns the transaction
  boundary; nested service calls share the same session.
- A request or job never waits for a second pooled connection while it holds one: with
  `DATABASE_POOL_SIZE` + `DATABASE_MAX_OVERFLOW` (5 + 5) such callers, each would wait for the
  others until the pool timeout. Work that needs its own session (the sign-in hooks, such as
  the guest-cart merge, whose failure must not affect the sign-in) starts only after the
  request's session has released its connection. `tests/integration/test_connection_pool.py`
  checks this.
- Connection budget (risk K8): an API process opens at most 11 connections, 10 in the pool and one that only the
  readiness check uses, so that load on the pool is never taken for an outage. A worker opens at most 10, a
  migration run one. The kernel drops a connection whose other side is gone after about a minute
  (`database/urls.py`, Linux).
- No network I/O inside a database transaction. The in-process payment
  simulator is the only exception because it performs no I/O.
- Audit events are written in the same transaction as the change they
  describe. Security events have no change to join: selected ones are written
  by one writer task from a bounded in-process queue, each in its own
  transaction (SECURITY 7.3). Side effects outside the database (notifications, external
  calls) are scheduled as jobs after commit.

### 3.8 Error Handling

Domain errors derive from a common application error type and are mapped
centrally in `api/` to RFC 9457 problem details
(`application/problem+json`).

| Error | HTTP | Notes |
|---|---|---|
| Validation error | 422 | Field-level details in `errors` |
| Not authenticated | 401 | No detail about account existence |
| Forbidden | 403 | Also used for failed CSRF validation |
| Not found | 404 | Also returned for objects the caller may not see |
| Conflict | 409 | Out of stock, invalid state transition, idempotency key reuse with a different payload |
| Rate limited | 429 | `Retry-After` header |
| Dependency unavailable | 503 | Database, Redis or provider outage |
| Unexpected error | 500 | Generic message only; details logged with correlation ID |

Example response:

```json
{
  "type": "https://eshop-ai.local/problems/out-of-stock",
  "title": "Product out of stock",
  "status": 409,
  "detail": "One or more items are no longer available.",
  "code": "out_of_stock",
  "correlation_id": "01JD…",
  "errors": [{ "field": "items[1].product_id", "code": "out_of_stock" }]
}
```

Implemented contract (SHOP-012):

- Responses use `application/problem+json`. `correlation_id` equals the
  `X-Request-ID` response header. An incoming `X-Request-ID` is accepted
  only if it is a single value matching `^[A-Za-z0-9._-]{8,64}$`;
  otherwise a new 32-character hex ID is generated and a warning (without
  the supplied value) is logged.
- Plain HTTP errors (404, 405, ...) use `type: "about:blank"`, the HTTP
  reason phrase as `title` and `detail`, and keep headers such as `Allow`.
  Validation, application and internal errors use
  `https://eshop-ai.local/problems/<code-with-dashes>`. Validation `errors`
  contain only field paths and error codes, never input values.
- Unexpected exceptions are caught by the request middleware, logged at
  ERROR and answered with a generic 500. If the response has already
  started, no second response is sent: the server aborts the connection
  and the access log marks the request with `response_aborted: true`.

Logging: one JSON object per line on stdout with `timestamp` (UTC, ms,
`Z`), `level`, `service`, `logger`, `event`, `correlation_id` (null outside
a request) and any `extra` fields that do not override core fields. The access log (`app.api.access`,
"request completed") records `method`, `route` (matched template or
`<unmatched>`, never the raw path or query), `status_code` (as sent),
`response_aborted` and `duration_ms`. Keys containing password, secret, token, authorization,
cookie, session, csrf, api_key or credential are replaced with
`[REDACTED]` by the formatter. Exceptions are logged as `exc_type` and
`exc_frames` only, never the message. `LOG_LEVEL` and `LOG_FORMAT`
(`json` or `console`) configure it.

Frontend server logs (SHOP-086) use the same first six fields with
`service: "eshop-frontend"`, one object per line on stdout, written by the
preload `frontend/server/json-logs.cjs` (container and `npm start`, not
`next dev`). The preload keeps a well-formed `X-Request-ID` or creates one
with the backend's rule; the `/api/v1` proxy and server-side reads send it to
the backend, so both sides log the same `correlation_id` (a cached public
read carries the ID of the request that filled the cache). A failed proxy
call logs `method`, `exc_type` and `code`, never the path or query. A failed
read of a page logs `backend read failed` (`frontend/src/lib/api/read-failures.ts`),
because the page may still answer 200 without that content: `endpoint` (the route
template, never identifiers or the query), `status`, `exc_type`, `code`, `timed_out`
and `repeated`. Expected answers (401, 403, 404, 422) are not logged. After 20 lines
in 10 s only the number of further failures follows (`backend read failures not logged`). Whatever
Next.js or React print is reduced: errors to `exc_type`, `exc_frames`, `code`
and `digest`; the startup lines (version, listen address, ready time) are kept;
all other text becomes `console output withheld`. The level is not
configurable.

## 4. Internal SDK and Integrations

Status: **Approved** ([ADR-0003](adr/0003-internal-sdk-and-provider-abstraction.md)); built in M5
(SHOP-053) with LLM and MCP parts in M6.

### 4.1 Capabilities

| Capability (`integrations/…`) | Interface operations (illustrative) | Adapters | Mock | Official SDK use | Status |
|---|---|---|---|---|---|
| `http` | shared client, request with policy | one client per application | transport stub | HTTP client library (`httpx2`) | Implemented (SHOP-053) |
| `product_data` | `fetch_products`, `fetch_prices`, `parse_file` | CSV/JSON files, demo dataset, external sources | fixture-backed | provider SDK where official | CSV/JSON and simulator approved; external sources off by default ([ADR-0017](adr/0017-product-data-sources.md)). `external/` HTTP source base (Redis cache, strict validation, `Retry-After`) and the local `fixture_source` adapter implemented (SHOP-058, [page](integrations/fixture-source.md)); no real provider registered |
| `storage` | `put_object`, `get_url`, `delete_object`, `exists`, `read_object` | local filesystem, S3-compatible | in-memory | AWS SDK for Python for S3 | Local filesystem approved ([ADR-0018](adr/0018-product-image-storage.md)); S3 deferred (UD-09, SHOP-093). Remote image ingestion (SHOP-062, implemented, off by default): `storage/ingest.py` fetches through a dedicated `HttpClient` (own `IMAGE_INGEST_ALLOWED_HOSTS` SSRF list, Gatekeeper provider `image_ingest`, response cap = `IMAGE_MAX_BYTES`), checks magic bytes, `storage/images.py` re-encodes with Pillow under a pixel cap (metadata dropped) and stores under `products/<id>/<sha256>.<ext>`; the worker-only `ingest_image` job (`modules/imports/images.py`) records licence, attribution, source URL, fetch time and hashes on `product_images` (migration 0021) and is idempotent per (product, source URL hash); `GET /api/v1/media/{key}` serves stored files read-only with `nosniff` and immutable caching (the `media-data` Compose volume is read-write in the worker, read-only in the backend) |
| `llm` | `LlmPort.generate_structured(schema, system, messages, *, max_output_tokens, timeout, scope)`, `generate_text`, `aclose`; results carry `LlmUsage` (input, output, cache creation, cache read tokens) and an outcome | `anthropic_adapter.py` (the only module importing `anthropic`, built lazily by `registry.build_llm` only after the start-up activation checks) | `MockLlm` (rule-based, no randomness or clock, default), `ScriptedMockLlm` (queue, records calls), `CompliantMockLlm` (obeys injections; injection suite only) | official `anthropic` SDK on the guarded `httpx2` transport (`SsrfGuard` host check per request, connect pinning, 1 MB response cap, `max_retries=0`, `trust_env=False`) (ADR-0020) | Implemented (SHOP-065), Anthropic adapter disabled by default and never called in tests. `GatekeptLlm` wraps every provider: real providers pass `Gatekeeper.check` then an atomic token and cents reservation before any request, settle to the reported usage, fail closed (a refusal or truncated reply is charged its usage; a timeout, cancellation, lost connection or bad 2xx body after the send keeps the reserved estimate; only a call that never left, such as a denial, SSRF block, failed connect or HTTP error envelope, is released; a denial makes zero requests); the mock uses the normal token budgets only; invalid structured output is retried once, then `InvalidModelOutput`; failures use the integration error taxonomy (`RateLimited` with `retry_after`, `Overloaded`, `Unavailable`, `Timeout`, `AuthenticationFailed`, `GenerationRefused`, `InvalidModelOutput`, `BudgetDenied`) |
| `aws` | narrow helpers only when deployed | S3, optional metrics | stubs | AWS SDK for Python | Deferred (M9/M10) |
| `jira` | `create_issue_draft`, `submit_issue` (approval) | Jira REST API via shared client | recorder | REST API unless an official SDK is confirmed | Proposed, M11 |
| `mcp` | tool registry, invoke tool with caller context | in-process tool server | in-process | official MCP Python SDK | Approved, M6; in-process, stdio local-only for public tools, HTTP deferred (ADR-0021) |

### 4.2 Cross-Cutting Behaviour

| Concern | Rule |
|---|---|
| Connection lifecycle | Clients are created once in the composition root, reused, and closed on shutdown. No client per call. |
| Timeouts | Every call has explicit connect and read timeouts from configuration (defaults: data sources 10 s, LLM 30 s per NFR-AI-012). |
| Bounded retries | Only transient failures (timeouts, 429, 5xx) on idempotent operations; maximum attempts and total duration; exponential back-off with jitter; honour `Retry-After`. Implemented through the shared retry policy (section 5). |
| Rate limits and quotas | Gatekeeper checks the provider quota before each call and records usage after it. |
| Idempotency | Writes carry idempotency keys (import upserts by source and external ID; Jira drafts keyed by incident ID). |
| Structured errors | Adapters translate provider errors into an integration error taxonomy: `Timeout`, `RateLimited`, `Unavailable`, `AuthenticationFailed`, `NotFound`, `InvalidResponse`, each with a `retryable` flag. Provider exceptions never escape adapters. |
| Response validation | Responses are validated with Pydantic and size-limited; content is untrusted. |
| Telemetry | One span per call; metrics for calls, latency, errors and (for LLMs) tokens; logs contain metadata only. |
| Mocks | Every capability has a deterministic mock selected by configuration; the default for local development and tests. |
| Credentials | Supplied by environment variables or managed secrets; least privilege; never logged. |

**Implemented (SHOP-053).** Layout under `backend/app/integrations/`:
`errors.py` (taxonomy: `TransientError` family `Timeout`, `RateLimited`,
`Unavailable`; `PermanentError` family `AuthenticationFailed`, `NotFound`,
`InvalidRequest`, `InvalidResponse`, `ResponseTooLarge`; `PolicyDeniedError`
and `SsrfBlocked`; `error_from_status` maps HTTP statuses), `policy.py`
(default policies), `registry.py` (config-selected adapters),
`http/{client,retry,ssrf,transport}.py`, `product_data/{port,models,parsing,
mock,csv_json}.py`, `storage/{port,keys,memory,local}.py`. The package
docstring states the adapter conventions. Composition:
`app/bootstrap_integrations.py` builds `app.state.integrations` (HTTP client,
policy, adapters) once and closes the client on shutdown.

- **Shared HTTP client:** one `httpx2` async client; explicit connect, read
  and total timeouts, connection limits, streamed size cap, retries only for
  idempotent methods (GET, HEAD, OPTIONS, PUT, DELETE) and transient errors
  with exponential back-off, full jitter and a bounded `Retry-After`; clock,
  sleep and random are injectable. Redirects are followed manually (at most 3)
  and each hop is re-validated; credentials are stripped on cross-host hops.
- **HTTP runtime dependency (`httpx2` and `httpcore2`, 2.16.x):** purpose: the
  async HTTP client and connection pool under the shared client (timeouts, streaming, limits).
  Licence BSD-3-Clause; published by Pydantic Services Inc. (original author Tom Christie) from
  `github.com/pydantic/httpx2` per the installed package metadata; both are pinned in `uv.lock`
  and scanned by pip-audit. Alternatives: `httpx` (no async-pool maintenance guarantee here),
  `aiohttp` (new dependency and different API) and the standard library (no HTTP/2 or pooling).
  The SSRF transport replaces the transport's private `_pool` with a guarded
  `AsyncConnectionPool` because no public hook exists; `tests/integrations/test_transport.py`
  asserts that the pool is the guarded one and that requests use `_pool`, so an upgrade that
  ignores it fails loudly. Loopback http is limited to explicit ports (`INTEGRATION_LOOPBACK_PORTS`
  plus the fixture URL's port).
- **SSRF guard (NFR-SEC-017):** https only, exact host allow-list (empty by
  default), no URL credentials, every DNS answer must be public (loopback,
  private, link-local, CGNAT, multicast, reserved, NAT64, 6to4, Teredo and
  metadata ranges refused; IPv4-mapped IPv6 judged by its IPv4 part), and
  the TCP connect goes to the validated IP (pinned network backend, TLS name
  checks still use the host name), which closes DNS rebinding.
- **Outbound policy hook:** `OutboundPolicy` (`check`/`record`, `Decision`)
  lives in `app/platform/outbound_policy.py`, below the integration layer,
  so the Gatekeeper (SHOP-054, a platform component) implements it without
  importing integrations (enforced by import-linter). The client calls
  `check` before every request attempt and makes no request on a deny.
  The default `EnabledProvidersPolicy` denies unless the external-sources
  flag is on and the provider is listed; `DenyAllPolicy` denies everything.
  Since SHOP-054 the composition root wires the Gatekeeper (below) as the
  client's policy instead of `EnabledProvidersPolicy`.
- **Contract tests:** `backend/tests/integrations/contract.py` holds the
  suites every `product_data` and `storage` adapter must pass; recorded and
  synthetic fixtures live in `backend/tests/fixtures/`.

**Packaging:** the SDK stays inside the backend. Extracting a shared
package is considered only when at least two independently deployed
services need it (section 13).

### 4.3 Frontend API Client from OpenAPI

**Implemented (SHOP-015, ADR-0010).** Generator: openapi-typescript. Files:
`backend/scripts/export_openapi.py`, `frontend/src/lib/api/openapi.json`,
`schema.d.ts` (generated, committed), `client.ts` (isomorphic core),
`server-client.ts`, `browser-client.ts`, `errors.ts`, `types.ts`. Commands:
`npm run generate:api` and the drift check `npm run check:api` (CI wiring:
SHOP-017).

1. FastAPI generates the OpenAPI document with stable operation IDs.
2. A script exports it to a committed file in the frontend.
3. openapi-typescript (UD-14, ADR-0010) produces TypeScript types.
4. A thin, hand-written client wraps `fetch` using those types and adds
   credentials, the CSRF header and problem-details error normalization.
5. CI regenerates the types and fails on any difference (AC-048).

## 5. Platform Components

All platform components except the Watchdog run **in-process** inside the API or worker. Each one prefers an existing framework or
infrastructure capability (FR-PLAT-016).

| Component | Responsibility | Interface (illustrative) | Built on | Status, milestone |
|---|---|---|---|---|
| Gatekeeper | Inbound rate limits, outbound provider quotas, AI token budgets, fallback decisions | `check(policy, key, cost)` returns allow or deny with retry time; `record(policy, key, usage)` | Redis counters; rate-limiting library for HTTP middleware | Implemented: inbound limits M3; outbound quotas, spending budgets, concurrency, AI token budgets and fallbacks M5 (SHOP-054, see below); SHOP-065: LLM providers (`kind: llm` policies) are gated by `FEATURE_EXTERNAL_LLM` instead of the product-source flag, non-mock token scopes are capped by `AI_REAL_PROVIDER_TOKENS_PER_DAY` and an estimated spending cap `AI_REAL_PROVIDER_CENTS_PER_DAY` (both default 0), reserved atomically together and settled to actual usage (`reserve_tokens`), and the `assistant` inbound rule exists (ADR-0020) |
| Watchdog | Reports the health of dependencies, worker, queue, dead letters, schedules and budgets; never repairs | `python -m app.watchdog`; `GET /metrics`, `/status` and `/health/live` on its internal port (section 5.3) | Own process from the backend image with read-only accounts; Prometheus and Alertmanager raise the alerts | Implemented, SHOP-090 (`app/watchdog/`) |
| Background workers | Execute asynchronous jobs with persisted state | `JobQueue.enqueue(session, job_type, payload, idempotency_key, run_at, actor_id, retry_of)`, `get`, `list_jobs`, `list_dead_lettered`, `retry`, `discard`, `cancel`; `JobRegistry`; `Worker` | PostgreSQL-backed runner ([ADR-0016](adr/0016-postgresql-job-runner-and-scheduler.md)); tables `jobs`, `job_attempts` (migration 0016); `SELECT ... FOR UPDATE SKIP LOCKED` claims with a lease and reclaim of expired leases; `hold_lease` fencing of handler transactions (section 3.6) | Implemented, SHOP-052 (`app/platform/jobs/`, `python -m app.worker`, Compose `worker`) |
| Scheduler | Declarative schedules with single execution | `ScheduleSpec` list built in `app/handlers.py`; `SCHEDULE_*_ENABLED` flag per schedule | Unique schedule-slot rows (`job_schedule_slots`, unique `(schedule_name, slot_start)`) inserted together with the enqueued job in one transaction ([ADR-0016](adr/0016-postgresql-job-runner-and-scheduler.md)) | Implemented, SHOP-052; first schedules: `session-cleanup` and `guest-cart-cleanup` |
| Notification manager | Channel-independent notifications with templates and delivery status | `NotificationManager.notify(session, user_id, template, data, channels, recipient_email, secrets, idempotency_key)`; `EmailSender` and `Sealer` ports; inbox `list_inbox`, `mark_read`; job `send_notification` | `app/platform/notifications/` (table `notifications`, migration 0017; plain-text templates; secrets sealed with Fernet; one idempotent job per email with the ADR-0016 retries); SMTP adapter to the local Mailpit catcher in `app/integrations/mail/` ([ADR-0019](adr/0019-local-mail-catcher.md)); API `GET /me/notifications`, `POST /me/notifications/{id}/read`; password reset in `app/modules/auth/password_reset*.py` (table `password_reset_tokens`, hashed tokens) | Implemented, SHOP-057 (ADV, behind `FEATURE_NOTIFICATIONS`) |
| Audit logging | Append-only record of back-office writes, security events and AI approvals | `record(actor, action, target, changes, context)`; `query(filters, cursor)` | PostgreSQL table, same transaction as the change | Implemented, SHOP-041 (`app/platform/audit/`; append-only through privileges and a trigger) |
| Feature flags | Typed, safe-by-default switches; public subset for the frontend | `is_enabled(flag)`; `public_flags()` (`context` added with targeting) | Typed `FEATURE_*` settings (incl. `FEATURE_EXTERNAL_LLM`, SHOP-065); `GET /api/v1/config/public-flags` (ADR-0009) | Implemented (SHOP-016, ADR-0009) |
| Retry management | Shared bounded retry policies | `RetryPolicy`: attempts (default 5), total duration, full-jitter exponential back-off; `TransientJobError` retries, `PermanentJobError` dead-letters | `app/platform/jobs/retry.py` (injectable clock and random source) | Implemented for jobs, SHOP-052; HTTP retry is SHOP-053 |
| Dead-letter handling | Hold exhausted jobs; inspect, retry or discard with audit | `list_dead_lettered()`, `retry(job_id, actor_id)` (new job linked by `retry_of`), `discard(job_id, actor_id)`; both audited | A dead-lettered job is `failed` with `dead_lettered_at`; `discarded_at` hides it from the DLQ view | Data model and API implemented, SHOP-052; admin API and UI (`/admin/jobs`, `/admin/jobs/dead-letter`, `/admin/jobs/{id}`) implemented, SHOP-056; `retries_of(job_id)` lists the linked retries |
| Circuit breakers | Stop calling failing providers temporarily | per-provider state: closed, open, half-open | Library, only when justified | Proposed, ADV M5 |

**Gatekeeper (SHOP-054, `backend/app/platform/gatekeeper/`).** `Gatekeeper`
implements `OutboundPolicy` and ENFORCES: `check(provider, operation, cost)`
returns `Decision(allowed, reason, retry_after_seconds, fallback)`; the shared
HTTP client raises `PolicyDeniedError` before any request on a deny, and
`record` frees the concurrency slot (also after errors). Denials: external flag
off, unknown or disabled provider, operation not allowed, request quota
(minute, hour, day, UTC windows), spending budget (integer cents per day and
month), concurrency limit, Gatekeeper unavailable. One Lua script checks every
limit and charges them atomically (no overshoot under parallel calls); counters
use `eshop:gk:` keys (inside the Redis ACL prefix); concurrency slots expire
after a TTL. Outbound and AI checks fail closed when Redis is unavailable.
`check_tokens(scope, estimated)` reserves AI tokens against per-request,
per-session and daily budgets; `record_tokens(scope, actual, reserved=...)`
settles them (used by the LLM wrapper and the assistant since M6). `apply_fallback` runs the
caller's handler for the hint (`cached`, `mock`, `skip`, `degraded_message`).
`InboundLimits` is a facade over the existing ADR-0014 rate limiter (same
counters and fail modes) listing every inbound limit. Policies come only from
typed settings, so request input cannot raise a budget. Use and budgets are
metrics (section 5.2); operators see them on the dashboard "Assistant and Gatekeeper" (section 10.5c, FR-PLAT-005, ADV).

**Three distinct control planes:**

| Concern | Purpose | Mechanisms | Owner |
|---|---|---|---|
| Application-level protection | Protect the application from abuse and invalid use | Input validation, authorization, CSRF, Gatekeeper inbound rate limits, idempotency | API and modules |
| Infrastructure monitoring | Detect failures and degradation | Health and readiness checks, Watchdog, metrics, traces, logs, alerts | Platform and DevOps |
| AI usage controls | Bound AI cost and behaviour | Gatekeeper token budgets, per-request limits (NFR-AI-010 to 017), tool allow-lists, feature flags, mock-by-default | AI module and Gatekeeper |

### 5.2 Metrics and Traces (SHOP-088, ADR-0028, implemented)

Both are off by default. Code reports through `app/core/telemetry/` (`metrics.count`, `tracing.span`, ...), which
does nothing until the composition root (`bootstrap_telemetry*.py`) installs the implementation in
`app/platform/telemetry/`. Two import contracts keep the Prometheus and OpenTelemetry libraries inside that package.
What collects them (Prometheus, Collector, dashboards, alerts) is section 10.5c (SHOP-089). The charts switch the metrics on.

**Who serves what.** Each process has its own port for `GET /metrics`, never on the public API or the storefront:

- **API** (`METRICS_PORT`, 9464): its own requests, assistant, Gatekeeper decisions and business events, and its own
  view of PostgreSQL and Redis.
- **Worker** (`WORKER_METRICS_PORT`, 9465): the jobs and imports it ran.
- **Watchdog** (`WATCHDOG_PORT`, 9466, section 5.3): the only source of the numbers of the whole system: queue, dead
  letters, workers, schedules, PostgreSQL connections, budgets. Alerts on them work while the API or worker is down.

**Sampled numbers** are read by a timer, not during a scrape, with a time limit for each source: `dependencies` by the
API (`METRICS_SAMPLE_INTERVAL_SECONDS`, 15 s), `database` and `budgets` by the Watchdog. When a source fails, its
metrics are absent and `eshop_sample_ok` is 0; an old value would look healthy.

**The contract.** Names, labels and values are defined in `app/core/telemetry/catalog.py`; dashboards and alerts
depend on them. A value outside its closed set is reported as `other`. No label holds a user, address, product,
search text, message or record ID.

| Metric | Type | Labels | Meaning | Process |
|---|---|---|---|---|
| `eshop_db_pool_connections` | gauge | `state` (idle, in_use) | Connections of this process's database pool | both, own numbers |
| `eshop_db_pool_limit` | gauge | none | Most connections this process's pool may open | both, own numbers |
| `eshop_gatekeeper_checks_total` | counter | `provider`, `check` (request, tokens), `result` | Gatekeeper decisions; result is allowed or the reason of the denial (budgets: *budget*) | both, own numbers |
| `eshop_http_requests_total` | counter | `method`, `route`, `status_class` (1xx, 2xx, 3xx, 4xx, 5xx) | Finished HTTP requests; errors are status_class 5xx (also responses cut off by an error) | API |
| `eshop_http_request_duration_seconds` | histogram | `method`, `route` | Time from the first byte of the request to the end of the response | API |
| `eshop_http_requests_in_progress` | gauge | none | HTTP requests being answered now | API |
| `eshop_db_server_connections` | gauge | none | Client connections of the whole PostgreSQL server | Watchdog |
| `eshop_db_server_connections_limit` | gauge | none | max_connections of the PostgreSQL server | Watchdog |
| `eshop_dependency_up` | gauge | `dependency` (database, redis) | 1 when the API's last readiness check of the dependency succeeded, else 0 | API |
| `eshop_sample_ok` | gauge | `source` (budgets, database, dependencies) | 1 when the last reading of the source worked; when 0, its metrics are absent | API (dependencies), Watchdog (the others) |
| `eshop_jobs_queue_depth` | gauge | `state` (due, running, scheduled) | Jobs that are due, wait for a later time (retries included) or are running | Watchdog |
| `eshop_jobs_dead_letters` | gauge | none | Jobs that failed for good and were not discarded | Watchdog |
| `eshop_jobs_dead_lettered_last_hour` | gauge | none | Jobs that failed for good in the last hour; a retry or discard does not lower it (FR-PLAT-014) | Watchdog |
| `eshop_jobs_retrying` | gauge | none | Queued jobs whose last execution failed (part of the queue depth) | Watchdog |
| `eshop_jobs_oldest_due_age_seconds` | gauge | none | How long the oldest due job has waited; 0 without one | Watchdog |
| `eshop_workers_alive` | gauge | none | Workers with a fresh sign of life (`WATCHDOG_WORKER_SILENT_SECONDS`); also 0 when none ever started | Watchdog |
| `eshop_workers_silent` | gauge | none | Workers without a fresh sign of life that neither stopped cleanly nor were replaced by a later one | Watchdog |
| `eshop_watchdog_state` | gauge | `component` (section 5.3), `state` (degraded, failed, ok, unknown) | 1 for the current state of the component, 0 for its other states | Watchdog |
| `eshop_watchdog_answer_seconds` | gauge | `dependency` (api, database, redis) | Time of the last answer to the Watchdog; absent when there was none | Watchdog |
| `eshop_watchdog_last_round_timestamp_seconds` | gauge | none | Unix time of the last completed round, whatever it found: the Watchdog's heartbeat | Watchdog |
| `eshop_worker_last_beat_age_seconds` | gauge | none | Seconds since the newest sign of life of any worker; absent when there never was one | Watchdog |
| `eshop_schedule_overdue` | gauge | `schedule` | 1 when the schedule's current slot has not fired in time, else 0; enabled schedules only, absent before a first run is due | Watchdog |
| `eshop_assistant_turns_total` | counter | `outcome` (cancelled, error, fallback, no_match, ok, refused) | Assistant turns by outcome | API |
| `eshop_assistant_turn_duration_seconds` | histogram | none | Time of one assistant turn (NFR-PERF-007 asks for 1 s with the mock provider) | API |
| `eshop_assistant_fallbacks_total` | counter | `reason` (ai_disabled, budget_exhausted, invalid_output, provider_unavailable, rate_limited, timeout) | Turns answered by keyword search instead of the model | API |
| `eshop_llm_requests_total` | counter | `provider`, `outcome` | Calls that reached the model provider; provider errors are all but ok and cancelled | API |
| `eshop_llm_request_duration_seconds` | histogram | `provider` | Time of one provider call | API |
| `eshop_llm_tokens_total` | counter | `provider`, `kind` (cache_read, cache_write, input, output) | Tokens the provider reported | API |
| `eshop_assistant_tool_calls_total` | counter | `tool`, `outcome` | Tool calls by outcome; denials are the outcomes that start with denied_ | API |
| `eshop_gatekeeper_budget_used` | gauge | `provider`, `budget` (requests_day, spend_day_cents, spend_month_cents, tokens_day) | Use of the budgets of the model provider and of approved providers this UTC day or month, reservations included | Watchdog |
| `eshop_gatekeeper_budget_limit` | gauge | `provider`, `budget` (requests_day, spend_day_cents, spend_month_cents, tokens_day) | The budgets; 0 means that nothing may be spent, no series means no limit | Watchdog |
| `eshop_rate_limited_total` | counter | `rule` | Requests refused with 429, once per rule that refused | API |
| `eshop_checkouts_total` | counter | `outcome` | Submitted checkouts: success is paid; replayed is a repeated submission | API |
| `eshop_payments_total` | counter | `outcome` (approved, declined, processing_error) | Simulated payment attempts of new orders | API |
| `eshop_inventory_adjustments_total` | counter | `reason` (correction, damaged, lost, received, returned) | Saved back-office stock adjustments | API |
| `eshop_jobs_finished_total` | counter | `job_type`, `outcome` | Ends of job executions; failed means dead-lettered, retried means it runs again | worker |
| `eshop_job_duration_seconds` | histogram | `job_type` | Run time of one job execution | worker |
| `eshop_imports_total` | counter | `outcome` (failed, partially_succeeded, succeeded) | Finished product imports | worker |
| `eshop_import_rows_total` | counter | `result` (created, failed, skipped, updated) | Rows of finished product imports | worker |
| `eshop_import_rows_per_second` | histogram | none | Rows per second of one import of at least 100 rows (NFR-PERF-009 asks for 16.7) | worker |

Value sets that are fixed at start-up: `route` (route templates; `unmatched` for an unknown path or a method that the path does not have), `job_type`, `schedule`, `tool`,
`provider`, `rule` (names of the rate limits). Errors are `status_class="5xx"` (the 5xx series of every known
operation exist from the start with 0), denied tool calls the outcomes that start with `denied_`, budget denials the
results that contain `budget`. `eshop_schedule_overdue` allows 120 s. The
libraries add `process_*` (CPU, memory, open files; Linux only).

**Traces.** OpenTelemetry spans go to a Collector (OTLP over HTTP, `TRACING_OTLP_ENDPOINT`), for a share of the
requests (`TRACING_SAMPLE_RATIO`). Spans: the request, each SQL statement and Redis command inside it, assistant steps,
tools and model calls, and the job, which continues the trace of the request that enqueued it
(`jobs.trace_context`, migration `0027`). Health probes, the worker's polling and `traceparent` headers of clients
are left out. Log lines of a recorded trace carry `trace_id`; spans carry the correlation ID.

The only attributes: `eshop.correlation_id`, `http.request.method`, `http.route`, `http.response.status_code`, `db.system.name`, `db.operation.name`, `eshop.job.type`, `eshop.job.attempt`, `eshop.assistant.step`, `gen_ai.tool.name`, `gen_ai.provider.name`, `gen_ai.request.model`, `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`, `eshop.outcome`, `error.type`.

**A missing, slow or broken Collector** costs spans only. A queue of 2,048 spans is sent by one background thread;
when it is full, spans are dropped. An export has 3 s, the shutdown 2 s. The log gets one line a minute at most.

### 5.3 Watchdog (SHOP-090, ADR-0028, implemented)

`python -m app.watchdog` asks every `WATCHDOG_INTERVAL_SECONDS` (15 s), all questions side by side, each with its own
limit (`WATCHDOG_LIMIT_SECONDS`, 3 s). A silent dependency costs its own answer only. It imports no business module.

| Component | Failed | Degraded |
|---|---|---|
| `database`, `redis` | No answer within the limit | Slower than `WATCHDOG_SLOW_SECONDS` (1 s) |
| `api` | `/ready` on the API's metrics port does not answer 200 | Slower than that |
| `worker` | No fresh beat (90 s) and no movement (`no_beat`, or `never_started`); or a fresh beat while a due job has waited 300 s and nothing moves | It works without a beat; or one worker is silent beside a healthy one |
| `queue` | never | A due job has waited 300 s, or more than 100 are due |
| `jobs` | never | 5 queued jobs or more failed the last time |
| `dead_letters` | never | A new one within an hour, also when it was retried or discarded since |
| `schedules` | never | An enabled schedule is more than 120 s late |
| `gatekeeper` | never | 80% of a budget is used: the model provider's, or the requests and spending of an approved provider |

- **`unknown`** means that the numbers could not be read (then PostgreSQL or Redis has failed) or do not exist yet
  (`schedules` of a new installation). It is never shown as `ok`.
- **No flapping:** a state changes after `WATCHDOG_ROUNDS_TO_CHANGE` rounds (3) that agree, and only as far as the
  mildest of them. A failure is therefore reported after 30 to 50 s.
- **Start-up:** for `WATCHDOG_WORKER_START_SECONDS` (120 s) after its own start the Watchdog calls a missing worker
  `unknown` (`may_be_starting`), not `failed`: both often start together.
- **The beat is a hint.** The application's role can write `worker_heartbeats`, so it counts only together with the
  queue: renewed leases, and the start and end times of the newest 100 jobs. Times more than 60 s in the future are no
  sign of life: such a worker counts as silent until its row is corrected or removed, such a schedule slot is ignored.
- **Output:** the metrics above; `GET /status` with states and times only; one log line for each change of state with a
  reason; `GET /health/live`, 503 when no round was completed for three intervals. A failed dependency never makes the
  Watchdog itself unhealthy.
- **The API is asked on its metrics port** (needs `METRICS_ENABLED=true` there). `/ready` passes the question on to
  `/health/ready` on the public port over loopback, so a hung public port is noticed and the frontend stays the only
  caller of that port (ADR-0028). It does not see the Service or network policy before the public port.
- **Not covered:** errors of a provider are counted where its calls are made (`eshop_llm_requests_total`, API). The
  Watchdog calls no provider.

## 6. Frontend Architecture

Status: stack **Approved**; structure **Confirmed** in SHOP-014. Implemented
(M3): the `(storefront)` routes (`/`, `/c/…`, `/p/[slug]`, `/search`,
`/compare`, `/cart`, `/checkout`, `/checkout/confirmation/[orderNumber]`),
`(auth)` (`/sign-in`, `/register`) and `(account)` (`/account`,
`/account/orders`, `/account/orders/[orderNumber]`, `/account/addresses`,
`/account/wishlist`); the same-origin `/api/v1` proxy route; `lib/api`
(generated types, typed server and browser clients with CSRF), `lib/format`;
shared form components in `components/forms`. Feature code currently lives in
`components/<feature>/` and `lib/<feature>/` rather than `features/`; customer
pages check the session on the server (no `middleware.ts`). The `(admin)` group
(SHOP-045, SHOP-040, SHOP-041) is implemented: `components/layout/admin-shell.tsx`,
the permission-to-item list in `lib/admin/nav.ts`, a layout gate (anonymous to
sign-in, no permission to a 403 view) and per-page `AdminPage` permission
checks (UX only; the backend authorizes). Pages so far: dashboard (headings
only), roles and audit; products, categories, inventory, orders and customers
are placeholders. Implemented (M6): the assistant page and widget (SHOP-068).

### 6.1 Structure

```
frontend/src/
  app/
    (storefront)/  (auth)/  (account)/  (admin)/
  features/<feature>/   components/, hooks/, api.ts, schemas.ts
  components/ui/        shadcn/ui primitives
  components/layout/    header, footer, navigation, admin shell
  lib/api/              generated types and typed client
  lib/format/           money (cents to en-US USD), dates
  middleware.ts         redirect-only route gating
```

### 6.2 Route Groups

| Group | Routes (illustrative) | Access |
|---|---|---|
| `(storefront)` | `/`, `/c/[...category]`, `/p/[slug]`, `/search`, `/compare`, `/cart`, `/checkout` | Public (checkout requires sign-in) |
| `(auth)` | `/sign-in`, `/register`, `/forgot-password` (ADV) | Public |
| `(account)` | `/account`, `/account/orders`, `/account/orders/[orderNumber]`, `/account/wishlist`, `/account/addresses` | Customer |
| `(admin)` | `/admin`, `/admin/products`, `/admin/categories`, `/admin/inventory`, `/admin/orders`, `/admin/customers`, `/admin/imports`, `/admin/jobs` (also `/admin/jobs/dead-letter`, `/admin/jobs/{id}`), `/admin/price-history`, `/admin/audit` | Back-office roles |

The AI assistant is a feature component available on storefront pages, not
a separate route group.

### 6.3 Components and Features

- Feature folders own their components, hooks and API calls; shared UI
  lives in `components/ui` (shadcn/ui on accessible primitives).
- Storefront pages also use Astryx `Card`, `Heading` and `Text` for surfaces and
  type (SHOP-127, [ADR-0026](adr/0026-astryx-storefront-design-components.md)).
  The back office uses shadcn/ui only.
- Pages compose features; features never import other features' internals.

### 6.4 Server versus Client Components and State

| Concern | Approach |
|---|---|
| Default rendering | Server components for pages and data loading |
| Client components | Only for interactivity: filters, cart controls, forms, assistant chat, admin tables |
| Server state | Fetched on the server for pages; mutations through the typed client, followed by route refresh. A client data-cache library is added only by ADR if needed. |
| URL state | Filters, sorting, pagination and comparison selections live in the URL (FR-SRCH-007, FR-CMP-003) |
| Local UI state | React state; no global store initially |
| Cart | The backend is the source of truth |

### 6.5 API Client and Same-Origin Access

- The browser calls `/api/v1/*` on the **same origin** as the frontend.
  **Implemented (SHOP-015):** a Next.js route handler
  (`frontend/src/app/api/v1/[...path]/route.ts`) forwards `/api/v1/*` to
  `BACKEND_INTERNAL_URL`, read at request time (not `rewrites`, which are
  fixed at build time in standalone output). It uses header allow-lists in
  both directions, rejects empty, `.` and `..` segments and answers 502
  `application/problem+json` when the backend is unreachable. A GET or HEAD whose
  connection the backend closes before answering is sent once more, within the same
  time limit; other methods are never repeated (SHOP-086). `/health/*` is not exposed. In the cloud, the entry point routes by path (UD-02). This
  avoids cross-site cookies and broad CORS rules.
- `GET /healthz` (SHOP-086) is the frontend's one probe route, for liveness
  and readiness alike. It answers 200 `{"status":"ok"}` with `no-store`,
  renders no page, calls nothing and skips the CSP middleware; other methods
  get 405 (`OPTIONS` 204). Readiness deliberately ignores the backend: with
  the backend down the frontend must stay in service to show its error
  pages, and restarting it would repair nothing.
- Server components call the backend's internal URL and forward the
  incoming session cookie only for authenticated pages; public catalog
  pages are fetched without credentials so they can be cached. Cookie
  forwarding is implemented (SHOP-032): `createServerApi(cookieStore)` /
  `serverApiForRequest()`; the plain `serverApi` stays public.
- The browser client fetches and caches the CSRF token from
  `GET /api/v1/auth/csrf`, attaches it to every state-changing request,
  retries once after a `csrf_failed` response and normalizes
  problem-details errors (implemented, SHOP-032).

### 6.6 Loading and Error States

- Each route segment defines `loading`, `error` and `not-found` states;
  skeletons for listings and product pages.
- Empty states for search, cart, wishlist and orders (NFR-USE-003).
- Error messages are user-friendly and include no internal details.

### 6.7 Accessibility and Responsive Design

- WCAG 2.2 AA target; keyboard operability and visible focus; semantic
  landmarks; labelled form controls; automated accessibility checks.
- Mobile-first Tailwind breakpoints from 360 px to 1920 px.
- English-only UI; money always formatted from integer cents by one
  shared USD formatter.

### 6.8 Hosting

The cloud hosting model (Next.js server in a container, static export
with CloudFront, or hybrid) is **Deferred** (UD-02, SHOP-093).

## 7. Database Architecture

Status: PostgreSQL **Approved**
([ADR-0007](adr/0007-postgresql-primary-database.md)); the schema below is
**implemented** (M2 to M5). The diagram is conceptual: there is no `roles` table
(section 7.1.2) and sessions are held in Redis (ADR-0012). Implemented in SHOP-023: async
engine (psycopg 3) and per-request sessions, Alembic with numbered
revisions, separate migration and application roles, statement timeout and
a database readiness check ([ADR-0011](adr/0011-postgresql-search-and-data-access.md)).

**Migration runs** (`migrations/env.py`, `app/database/migration_guard.py`) exclude each other with a PostgreSQL
advisory lock inside the transaction that holds all schema changes. A second run waits up to 120 s, then reads
the revision and has nothing left to do. A failed or killed run rolls back completely, so the
previous release keeps working. A failed run frees the lock at once; after a killed process (`kill -9`) the server
notices only when the statement that is running ends, and the lock stays held until then. Before that a run waits up to 60 s for PostgreSQL to accept connections; a reached
connection limit is waited for as well, wrong credentials or a missing database fail at once. Migrations must therefore stay inside the transaction (no
`autocommit_block`, no `CREATE INDEX CONCURRENTLY`; a test checks this).

### 7.1 Conceptual Entity Relationship Diagram

```mermaid
erDiagram
  USERS ||--o{ USER_ROLES : has
  ROLES ||--o{ USER_ROLES : grants
  USERS ||--o{ SESSIONS : owns
  USERS ||--o{ ADDRESSES : has
  CATEGORIES ||--o{ CATEGORIES : parent_of
  CATEGORIES ||--o{ CATEGORY_ATTRIBUTES : defines
  CATEGORIES ||--o{ PRODUCTS : contains
  BRANDS ||--o{ PRODUCTS : makes
  PRODUCTS ||--o{ PRODUCT_SPECS : has
  CATEGORY_ATTRIBUTES ||--o{ PRODUCT_SPECS : types
  PRODUCTS ||--o{ PRODUCT_IMAGES : shows
  PRODUCTS ||--|| INVENTORY_ITEMS : stocked_as
  PRODUCTS ||--o{ INVENTORY_MOVEMENTS : moves
  USERS ||--o| CARTS : owns
  CARTS ||--o{ CART_ITEMS : contains
  PRODUCTS ||--o{ CART_ITEMS : added_as
  USERS ||--o{ ORDERS : places
  ORDERS ||--|{ ORDER_ITEMS : contains
  PRODUCTS ||--o{ ORDER_ITEMS : snapshot_of
  ORDERS ||--o{ ORDER_STATUS_EVENTS : tracks
  ORDERS ||--o{ SIMULATED_PAYMENTS : attempts
  PRODUCTS ||--o{ PRICE_HISTORY : priced
  USERS ||--o{ IMPORT_JOBS : requests
  IMPORT_JOBS ||--o{ IMPORT_JOB_ERRORS : reports
  USERS ||--o{ AUDIT_EVENTS : performs

  USERS {
    bigint id PK
    text email UK "unique on lower(email)"
    text password_hash "Argon2id"
    text display_name
    text status
    timestamptz created_at
  }
  ROLES {
    smallint id PK
    text name UK
  }
  USER_ROLES {
    bigint user_id FK
    smallint role_id FK
  }
  SESSIONS {
    text id_hash PK "held in Redis, ADR-0012"
    bigint user_id FK
    text csrf_token_hash
    timestamptz expires_at
    timestamptz last_seen_at
  }
  ADDRESSES {
    bigint id PK
    bigint user_id FK
    text line1
    text city
    text postal_code
    text country_code
  }
  BRANDS {
    bigint id PK
    text slug UK
    text name
  }
  CATEGORIES {
    bigint id PK
    bigint parent_id FK
    text slug
    text name
    int sort_order
  }
  CATEGORY_ATTRIBUTES {
    bigint id PK
    bigint category_id FK
    text key
    text data_type
    text unit
    boolean filterable
    boolean comparable
  }
  PRODUCTS {
    bigint id PK
    text sku UK
    text slug UK
    bigint category_id FK
    bigint brand_id FK
    text name
    text mpn
    text gtin
    int price_cents
    int list_price_cents
    text status
    text source
    text external_id
    timestamptz last_synced_at
  }
  PRODUCT_SPECS {
    bigint product_id FK
    bigint attribute_id FK
    numeric value_numeric
    text value_text
    boolean value_bool
  }
  PRODUCT_IMAGES {
    bigint id PK
    bigint product_id FK
    text storage_key
    text source_url
    text license
    text attribution
    int position
  }
  INVENTORY_ITEMS {
    bigint product_id PK "also FK to PRODUCTS"
    int on_hand "CHECK on_hand >= 0"
    int low_stock_threshold
    timestamptz updated_at
  }
  INVENTORY_MOVEMENTS {
    bigint id PK
    bigint product_id FK
    int delta
    text reason
    bigint order_id FK
    bigint actor_id FK
    timestamptz created_at
  }
  CARTS {
    bigint id PK
    bigint user_id FK "null for guest carts"
    text guest_token_hash UK
    timestamptz updated_at
  }
  CART_ITEMS {
    bigint cart_id FK
    bigint product_id FK
    int quantity
    int price_cents_when_added
  }
  ORDERS {
    bigint id PK
    text order_number UK "random, non-sequential"
    bigint user_id FK
    text status
    int subtotal_cents
    int shipping_cents
    int total_cents
    jsonb shipping_address "snapshot"
    text idempotency_key
    text request_hash
    timestamptz created_at
  }
  ORDER_ITEMS {
    bigint id PK
    bigint order_id FK
    bigint product_id FK
    text sku "snapshot"
    text product_name "snapshot"
    int unit_price_cents "snapshot"
    int quantity
    int line_total_cents
  }
  ORDER_STATUS_EVENTS {
    bigint id PK
    bigint order_id FK
    text status
    text note
    timestamptz occurred_at
  }
  SIMULATED_PAYMENTS {
    bigint id PK
    bigint order_id FK
    text outcome
    int amount_cents
    text simulator_reference
    timestamptz created_at
  }
  PRICE_HISTORY {
    bigint id PK
    bigint product_id FK
    int old_price_cents
    int new_price_cents
    text source
    timestamptz changed_at
  }
  IMPORT_JOBS {
    bigint id PK
    bigint requested_by FK
    bigint retry_of FK
    text source
    text status
    int created_count
    int updated_count
    int skipped_count
    int failed_count
    timestamptz created_at
  }
  IMPORT_JOB_ERRORS {
    bigint id PK
    bigint job_id FK
    int row_number
    text reason
  }
  AUDIT_EVENTS {
    bigint id PK
    bigint actor_id FK
    text action
    text target_type
    text target_id
    jsonb changes "redacted"
    text correlation_id
    timestamptz occurred_at
  }
```

Wishlist items, demo reviews, platform job tables and notifications follow
the same conventions and are omitted for readability.

### 7.1.1 Implemented Catalog and Inventory Schema (SHOP-024)

Migration `0002` creates the tables below. Differences from the conceptual
diagram: category slugs are unique across the tree (not only per parent),
so a category URL needs one slug; categories store `depth` (0 to 3);
products carry the denormalized rating (`rating_average`, `rating_count`)
and `search_text` for search (ADR-0011); demo reviews are stored in
`product_reviews` with `is_demo`. Price history arrives with the back
office (M4), the inventory movement ledger with checkout (M3).

The idempotent demo data seeder (`python -m app.seed demo`, SHOP-025) loads the demo catalog, reviews and stock into these tables.

```mermaid
erDiagram
  CATEGORIES ||--o{ CATEGORIES : parent_of
  CATEGORIES ||--o{ CATEGORY_ATTRIBUTES : defines
  CATEGORIES ||--o{ PRODUCTS : contains
  BRANDS ||--o{ PRODUCTS : makes
  PRODUCTS ||--o{ PRODUCT_SPECS : has
  CATEGORY_ATTRIBUTES ||--o{ PRODUCT_SPECS : types
  PRODUCTS ||--o{ PRODUCT_IMAGES : shows
  PRODUCTS ||--o{ PRODUCT_REVIEWS : reviewed_in
  PRODUCTS ||--o| INVENTORY_ITEMS : stocked_as
  CATEGORIES {
    bigint id PK
    bigint parent_id FK
    text slug UK
    text name
    smallint depth "0-3, root iff no parent"
    smallint sort_order
  }
  CATEGORY_ATTRIBUTES {
    bigint id PK
    bigint category_id FK
    text key "UK with category_id"
    text data_type "numeric, text, boolean"
    text unit
    boolean filterable
    boolean comparable
  }
  BRANDS {
    bigint id PK
    text slug UK
    text name
  }
  PRODUCTS {
    bigint id PK
    text sku UK
    text slug UK
    bigint category_id FK
    bigint brand_id FK
    text name
    int price_cents ">= 0"
    int list_price_cents ">= price_cents"
    text status "draft, active, archived"
    text source "UK with external_id"
    text external_id
    timestamptz last_synced_at
    numeric rating_average "1-5 or null"
    int rating_count
    text search_text
  }
  PRODUCT_SPECS {
    bigint product_id PK
    bigint attribute_id PK
    numeric value_numeric
    text value_text
    boolean value_bool "exactly one value set"
  }
  PRODUCT_IMAGES {
    bigint id PK
    bigint product_id FK
    text storage_key
    text license
    text attribution
    smallint position "UK with product_id"
  }
  PRODUCT_REVIEWS {
    bigint id PK
    bigint product_id FK
    smallint rating "1-5"
    boolean is_demo
    text source "UK with external_id"
  }
  INVENTORY_ITEMS {
    bigint product_id PK
    int on_hand ">= 0"
    int low_stock_threshold ">= 0"
  }
```

- Availability is derived, never stored: `out_of_stock` at zero,
  `low_stock` up to the threshold, otherwise `in_stock`
  (`app/modules/inventory/domain.py`; the SQL selectable used by catalog
  queries applies the same rule and is tested against it).
- A product's attribute schema is its category's attributes plus those of
  its ancestors; specification values are validated against the attribute
  type before they are written (`app/modules/catalog/domain.py`).
- Import contracts (`backend/pyproject.toml`) forbid the catalog module
  from importing inventory ORM models and the inventory module from
  importing the catalog.

### 7.1.2 Implemented Roles and Audit Schema (SHOP-040, SHOP-041)

Migration `0009` adds `user_roles` and `0010` adds `audit_events`. Differences from the
conceptual diagram: there is no `roles` lookup table, because roles are a code-level enum
(`app/core/permissions.py`) and the CHECK `ck_user_roles_known_role` lists them (SHOP-049,
migration `0014`, added `catalog_manager`, `order_manager` and `devops_operator`); permissions
are code-level too.

- `user_roles(user_id FK users ON DELETE CASCADE, role text, granted_by FK users ON DELETE
  SET NULL, granted_at timestamptz)`, primary key `(user_id, role)`, index on `role`. A user
  without rows is a customer.
- `audit_events(id bigint identity, actor_id FK users NULL, actor_label text, action text,
  target_type text, target_id text, changes jsonb, correlation_id text, occurred_at timestamptz
  default now())` with indexes on `(occurred_at)`, `(actor_id, occurred_at)` and
  `(target_type, target_id)`. `actor_id` is NULL for system actors (`actor_label` such as
  `system:cli`); it has no ON DELETE action, so users with history are never deleted.
- **Append-only:** `UPDATE`, `DELETE` and `TRUNCATE` are revoked from the application role,
  the trigger `audit_events_append_only` raises on `UPDATE` or `DELETE` for every role, and
  `audit_events_no_truncate` (migration `0025`) on `TRUNCATE`, cascades included. Only the
  owner can switch a trigger off; the test cleanup does that inside one transaction, on a
  `*_test` database only.
- The last-administrator rule uses a transaction-scoped advisory lock
  (`pg_advisory_xact_lock`) taken before the check, so concurrent revokes and disables
  serialize.
- **Back-office order search (SHOP-044, migration `0013`, additive):** indexes
  `ix_orders_status_created_at (status, created_at)`, `ix_orders_created_at (created_at)` and
  `ix_orders_order_number_pattern (order_number text_pattern_ops)` for order-number prefix
  search. No table or column changes.
- **Admin order and customer use cases (SHOP-044):** the admin module composes the public
  interfaces of orders (`OrdersAdminService`), users (`CustomerDirectory`, masking) and payments
  (`PaymentsService.attempts`). `orders.transitions.OrderTransitions` is the single place that
  applies a status change (state table, restock on cancel, tracking number, status event), used by
  the customer cancellation and the back office. A transition locks the order row (`FOR UPDATE`),
  applies the change, writes the audit entry and commits once, so a concurrent conflicting change
  waits for the lock, then fails with `invalid_transition` (409); exactly one wins.

### 7.1.5 MFA Schema (SHOP-047)

Migration `0015`: `user_mfa(user_id PK FK users ON DELETE CASCADE, secret_encrypted text, confirmed_at timestamptz NULL, last_used_step bigint NULL, created_at)` (pending until `confirmed_at`) and `mfa_recovery_codes(id identity, user_id FK CASCADE, code_hash text, used_at timestamptz NULL, created_at, UNIQUE(user_id, code_hash))`. Redis: `eshop:mfa-pending:<SHA-256 of cookie token>` (5 minutes). Session records gain `public_id`, `device` and `reauthenticated_at` (SHOP-047, SHOP-048).

### 7.1.3 Implemented Catalog Administration Schema (SHOP-042)

Migration `0011` is additive: `categories.updated_at timestamptz default now()` (optimistic
concurrency token), `categories.archived_at timestamptz NULL` (soft archive; archived
categories are excluded from every public query) and `category_attributes.required boolean
default false`. `products.status` (`draft|active|archived`) and `products.updated_at` already
existed; customer queries only read `status = 'active'`. Admin-created products use
`source = 'admin'`, `external_id = sku`. Image references are stored in
`product_images.storage_key` (`demo/...` path or the allow-listed https URL).

- Status rules: draft to active, active to archived, archived to draft or active; the same
  status is a no-op. Activation needs a non-archived category, a positive price, an image and
  all required specifications. There is no hard delete.
- Categories: depth at most 3 (CHECK `depth_range`), no cycles, unique slugs, sibling order
  resequenced on move. Structure writes serialize on `pg_advisory_xact_lock`; activation takes
  `FOR SHARE` and archiving `FOR UPDATE` on the category row. A category with active products
  or non-archived subcategories cannot be archived. Attribute edits that would invalidate
  products are refused (`attribute_in_use`, `schema_conflict`).
- Concurrency: updates carry `updated_at`; the row is locked, compared, and re-stamped with
  `clock_timestamp()`. Problem codes: `stale_record`, `slug_taken`, `sku_taken`,
  `invalid_status_transition`, `activation_blocked`, `category_cycle`,
  `category_depth_exceeded`, `category_archived`, `category_has_active_products`,
  `category_has_active_children`, `attribute_in_use`, `schema_conflict` (all 409),
  `invalid_catalog_data` (422).

### 7.1.4 Inventory Adjustments (SHOP-043)

Migration `0012` (additive) adds to `inventory_movements`: `adjustment_reason text`, `note text`
and `actor_id FK users ON DELETE RESTRICT`, with indexes on `actor_id` and `created_at`.
Checks: `adjustment_reason` is NULL or one of `received`, `returned`, `damaged`, `lost`,
`correction`; a `reason = 'adjustment'` row must have a reason code and an actor; `sale` and
`cancellation` rows must have none of the three; `note` is at most 500 characters.

- **Delta, not "set to N":** an adjustment is a signed non-zero `delta` (at most 100 000) under
  the row lock, so two concurrent operators never overwrite each other with stale absolute
  levels. `received` and `returned` must be positive, `damaged` and `lost` negative,
  `correction` either (`invalid_adjustment` otherwise). The result must stay within 0 and
  1 000 000 (`stock_would_be_negative`, `stock_limit_exceeded`, both 409).
- The low-stock rule is the existing `availability_of` / `availability_rows`; the overview
  status filter reuses it. The threshold is 0 to 10 000; an unchanged value writes and audits
  nothing.
- The overview searches name or SKU through `CatalogLookup.search_ids` (at most 2000 matches,
  `LIKE` wildcards escaped) and reads stock through `StockAdministration`; admin imports no
  table of another module. A product without a stock row starts at zero when first adjusted.

### 7.2 Principal Entities

| Entity | Purpose |
|---|---|
| Users, roles, user roles | Identity and RBAC; a user may hold several roles |
| Sessions | Server-side session records held in Redis with these fields, not in PostgreSQL (ADR-0012). Each record carries the `users.credential_version` it was issued with; the request dependency compares it with the database on every authenticated request (migration 0022), so a password change ends older sessions synchronously, independent of Redis and of the `auth.revoke_user_sessions` job |
| Categories, category attributes | Category tree and the per-category specification schema that drives validation, facets and comparison |
| Brands, products | Sellable items with status, prices in cents and source metadata (source, external ID, last synchronization) |
| Product specifications | Typed attribute values (numeric, text or boolean) per product, enabling facets |
| Product images | Image references with storage key, source URL, license and attribution |
| Inventory items, movements | Current stock per product and an append-only movement ledger |
| Carts, cart items | Guest or customer cart; prices are recalculated from the catalog, the added price is kept only for change notices |
| Orders, order items, status events | Purchase records with price and address snapshots and a tracking timeline |
| Simulated payments | Outcome of each simulated payment attempt; no card data |
| Price history | Every price change with source and time |
| Import jobs, job errors | Import runs, counts, retry linkage and per-row errors |
| Audit events | Append-only record of who changed what, when |

### 7.3 Keys and Constraints

| Rule | Detail |
|---|---|
| Primary keys | `bigint` identity columns (Proposed). Public references use slugs (products, categories) or random order numbers, never sequential IDs in customer URLs. |
| Foreign keys | Declared for every relationship with `ON DELETE RESTRICT`; products and categories are archived, not deleted. |
| Unique constraints | `lower(email)`; `products.sku`; `products.slug`; `(categories.parent_id, slug)`; `(category_attributes.category_id, key)`; `(products.source, external_id)`; `gtin` where present; `(brand_id, mpn)` where present; `(cart_items.cart_id, product_id)`; `(orders.user_id, idempotency_key)`; `orders.order_number`; `(user_roles.user_id, role_id)` as composite primary key. |
| Check constraints | All `*_cents` columns `>= 0`; `on_hand >= 0`; `quantity > 0`; `line_total_cents = unit_price_cents * quantity`; status columns restricted to their state sets. |
| Money | Integer `*_cents` columns only; no currency column because USD is the only currency ([ADR-0005](adr/0005-integer-cents-usd.md)). `integer` holds item prices; aggregates use `bigint`. |

### 7.4 Indexing Strategy

| Access pattern | Index |
|---|---|
| Category listings | `products (category_id, status)`, plus `price_cents` for range filters and sorting |
| Keyword search | GIN full-text index on `products.search_vector` and GIN trigram index on `products.search_text` ([ADR-0011](adr/0011-postgresql-search-and-data-access.md)) |
| Facets | `product_specs (attribute_id, value_numeric)` and `(attribute_id, value_text)` |
| Customer orders | `orders (user_id, created_at DESC)` |
| Admin order queues | `orders (status, created_at)` |
| Price history | `price_history (product_id, changed_at DESC)` |
| Audit search | `audit_events (occurred_at)`, `(actor_id, occurred_at)`, `(target_type, target_id)` |
| Import history | `import_jobs (status, created_at)` |
| Foreign keys | Every foreign key column is indexed |

Indexes are added for measured query patterns; each migration that adds
one states the query it serves.

### 7.5 Inventory Consistency and Transactional Boundaries

The initial checkout uses **no stock reservation** (FR-CHK-004 is
optional). Overselling is prevented by a single transaction (FR-CHK-007,
NFR-REL-001):

1. Lock the customer's cart row, then read its lines and prices. Lock their
   inventory rows with `SELECT … FOR UPDATE`, in ascending product ID order
   to avoid deadlocks.
2. Verify `on_hand >= quantity` for each line; otherwise roll back and
   return `409 out_of_stock`.
3. Run the in-process payment simulator.
4. On approval, decrement stock, insert movements, the order, order items
   and the payment record; on decline, insert the `payment_failed` order
   and payment record without changing stock.
5. Write the audit and status events, then commit.

The `CHECK (on_hand >= 0)` constraint is a final safeguard. A conditional
`UPDATE … WHERE on_hand >= :quantity` is an acceptable alternative to
explicit row locks; the choice is confirmed in SHOP-037.

| Use case | Transaction scope | Concurrency control |
|---|---|---|
| Place order | Stock check and decrement, order, items, payment, audit | Cart row lock, then stock row locks; idempotency key unique constraint |
| Cancel order before shipment | Status change, restock movement, audit | Row lock on the order |
| Admin stock adjustment (implemented, SHOP-043) | Inventory update, movement, audit | `SELECT ... FOR UPDATE` on the inventory row (the lock checkout and cancellation take), so adjustments serialize with them; negative result refused (`stock_would_be_negative`) |
| Admin product update | Product, specifications, price history, audit | Row lock plus optimistic concurrency on an update timestamp: a retry or a concurrent edit gets 409 and adds no history row |
| Import batch | One batch of upserts with price history | Unique source and external ID; idempotent upserts |
| Cart change (add, update, remove, accept prices) | Cart lines | Cart row lock, the one checkout takes; a guest also takes the guest session lock |
| Cart merge on sign-in | Cart lines merge | Guest session lock, guest cart lock, then customer cart lock; unique cart and product pair |

Lock order (FR-CHK-005): order idempotency key, guest session (advisory lock), cart row (guest
before customer), stock rows in product ID order. Checkout locks the cart before it reads the lines,
so two checkouts of one cart with different keys give one order: the second finds the cart empty
(`409 cart_empty`). A cart change made during a checkout waits and applies to the cart left
afterwards. A declined payment leaves the cart for a retry, and buying the same items again later is
not restricted. There is no database constraint for this rule: checkout is the only code that creates
orders, and a constraint would need a new cart-version column and migration.

A guest change and the sign-in merge take turns on the guest session lock. Sign-in deletes the guest
session before it merges, so a change that gets the lock afterwards is refused with
`409 cart_changed` and writes nothing; one that got it first is merged. A live guest whose old cart
was removed by the cleanup job gets a new one (at most three attempts, then `409 cart_changed`). The
storefront reloads the cart on `cart_changed`, and on `cart_empty` replaces the checkout form with a
link to the order history.

### 7.6 Historical Purchase Prices

Order items copy `sku`, `product_name` and `unit_price_cents` at purchase
time, and orders copy the shipping address. Later catalog changes never
alter past orders. Price changes are also recorded in `price_history` with the old and new price, the
source, the time and, for a back-office edit or approval, the acting user (`actor_user_id`,
migration `0024`; NULL for imports, scheduled syncs and rows older than that migration). The price
history API does not return the actor: staff identities are read in the audit log.

### 7.7 Payment Data

`simulated_payments` stores only the outcome, amount, simulator reference
and timestamp. The schema has no column that could hold card numbers,
CVV or bank details (FR-PAY-003).

## 8. API Architecture

Status: **Proposed** conventions, confirmed in SHOP-010 and SHOP-026.

| Topic | Convention |
|---|---|
| Versioning | URL prefix `/api/v1`. Additive changes stay in v1; breaking changes require `/api/v2` and a deprecation notice. Health endpoints are unversioned. |
| Resources | Plural nouns, kebab-case paths, snake_case JSON fields (matching generated types). State transitions are action sub-resources, for example `POST /orders/{order_number}/cancel`. |
| Pagination | Page-based (`page`, `page_size`, max 100) for catalog listings that need totals and facet counts; cursor-based for audit events and job history. Responses: `items`, pagination metadata, and `facets` where relevant. |
| Filtering | Allow-listed query parameters, for example `brand`, `price_min_cents`, `price_max_cents`, `availability`, `rating_min`, and attribute filters such as `attr.ram_gb.min=16`. Unknown parameters return 422. |
| Sorting | `sort` from an allow-list: `relevance`, `price_asc`, `price_desc`, `newest`, `rating`. |
| Validation | Pydantic models for every request and response; request bodies reject unknown fields. |
| Errors | RFC 9457 problem details (section 3.8). |
| Authentication | Server-side session cookie: `HttpOnly`, `Secure` outside local HTTP, `SameSite=Lax`, `__Host-` prefix in TLS environments ([ADR-0004](adr/0004-cookie-sessions-and-csrf.md)). |
| Authorization | Role and object-level checks on every endpoint; customer endpoints use `/me` paths, not user IDs. |
| CSRF | Synchronizer token bound to the session, fetched from `GET /api/v1/auth/csrf`, sent in `X-CSRF-Token` on unsafe methods; `Origin` verified. Implemented: `Origin` (else `Referer`) verification of unsafe requests (SHOP-019, SHOP-032) and the token (SHOP-032; `403 csrf_failed`; client retries once after refreshing it). |
| CORS | Explicit allow-list from `ALLOWED_ORIGINS` (never `*`), credentials allowed; the same-origin proxy is the primary path. Implemented (SHOP-019). |
| Rate limiting | Gatekeeper middleware; `429` with `Retry-After`. |
| Request size | 1 MiB body limit on every endpoint (`413 request_too_large`, `app/api/body_limit.py`, enforced before routing; the frontend proxy applies the same limit). The import upload has its own limit (SECURITY section 9). |
| Idempotency | `Idempotency-Key` header required on `POST /api/v1/orders`; same key and payload returns the original order; same key with a different payload returns 409. |
| OpenAPI | Served at `/api/v1/openapi.json`; interactive docs enabled locally and protected or disabled in shared environments. |

**Representative endpoint groups** (all implemented except the Operations group):

| Group | Base path | Examples | Access |
|---|---|---|---|
| Health (implemented, SHOP-013) | `/health` | `GET /health/live` (always `200 {"status":"ok"}`), `GET /health/ready` (`200 {"status":"ready"}` after start-up, `503 {"status":"not_ready"}` before start-up and once shutdown begins; and while PostgreSQL is unreachable, SHOP-023; Redis is checked but tolerated; the checks run side by side with a common limit of 0.8 s, so the answer comes within about a second even when a dependency is silent) | Public |
| Config (implemented, SHOP-016) | `/api/v1/config` | `GET /config/public-flags` (`200 {"ai_assistant": false, "ai_assistant_streaming": false}`; allow-listed flags only, `Cache-Control: no-store`) | Public |
| Auth (implemented, SHOP-031) | `/api/v1/auth` | `GET /csrf` (creates a guest session when needed; `{csrf_token}`), `GET /session` (`{authenticated, user}`), `POST /register` (202, identical response whether or not the email exists), `POST /sign-in` (new session; generic 401), `POST /sign-out` (204), `POST /password` (204; revokes all sessions, issues a fresh one), `GET /sessions` (own active sessions: `id`, `created_at`, `last_seen_at`, `device`, `current`; SHOP-048), `DELETE /sessions/{id}` (204; 404 for unknown or foreign IDs), `POST /sessions/revoke-others` (`{revoked}`). `GET /mfa`, `POST /mfa/enroll`, `POST /mfa/confirm`, `POST /mfa/verify` (pre-auth, pending-sign-in cookie), `POST /mfa/disable`, `POST /mfa/recovery-codes` (body `{code}`), `POST /reauthenticate` (SHOP-047; `POST /sign-in` may answer `{mfa_required: true}` without a session). Operation IDs `auth_*`; all responses `Cache-Control: no-store` | Public or session |
| Profile (implemented, SHOP-038) | `/api/v1/me` | `GET /me` (`profile_get`), `PATCH /me` (`profile_update`, `display_name` only), `GET/POST /me/addresses` (`addresses_list`, `addresses_create`; at most 10, the first is the default, `409 address_limit_reached`), `PATCH/DELETE /me/addresses/{address_id}` (`addresses_update`, `addresses_delete`; another customer's address is `404`) | Customer |
| Catalog (implemented, SHOP-026, SHOP-027) | `/api/v1/categories`, `/api/v1/products` | `GET /categories` (tree), `GET /categories/{slug}` (breadcrumb, subcategories, own and inherited attribute schema), `GET /products` (active products; `q`, `category` including subcategories, `brand`, `price_min_cents`, `price_max_cents`, `availability`, `rating_min`, and for the selected category `attr.<key>` or `attr.<key>.min`/`.max`; `sort=relevance\|newest\|price_asc\|price_desc\|rating`; `page`, `page_size` with `page * page_size` ≤ 10,000; response `items`, `pagination` and `facets`), `GET /products/{slug}` (specifications, images, labeled demo reviews; draft and archived products are 404). Availability categories only, never stock counts. Planned: `GET /products/compare?slugs=…` (M3) | Public |
| Search (implemented, SHOP-027) | `/api/v1/search` | `GET /search?q=…` (required keywords with typo tolerance, the same filters, facets and sorting as `GET /products`, default sort `relevance`; [ADR-0011](adr/0011-postgresql-search-and-data-access.md)) | Public |
| Cart and wishlist (implemented, SHOP-036) | `/api/v1/cart`, `/api/v1/me/wishlist` | `GET /cart` (empty without a session or cart; never creates a session), `PUT /cart/items/{product_id}` `{quantity}` (sets the quantity; `409 insufficient_stock` without counts, `422 invalid_quantity` above `CART_MAX_QUANTITY_PER_ITEM`, `404` for inactive products), `DELETE /cart/items/{product_id}`, `POST /cart/acknowledge-changes`; wishlist: `GET /me/wishlist`, `PUT`/`DELETE /me/wishlist/{product_id}`, `POST /me/wishlist/{product_id}/move-to-cart`. Operation IDs `cart_*` and `wishlist_*`; responses carry per-line notices (`price_changed`, `availability_changed`, `unavailable`), `subtotal_cents`, `item_count` and `shipping_options` (`method`, `price_cents`, `total_cents` per shipping method, from the checkout's own rate function; send the chosen `total_cents` as `expected_total_cents`; empty for an empty cart); a wishlist holds at most `WISHLIST_MAX_ITEMS` products (`409 wishlist_full`), and `Cache-Control: no-store`. Clients never send prices (unknown fields are rejected). `product_id` is also part of the catalog product summary | Cart: guest or customer; wishlist: customer |
| Orders | `/api/v1/orders` | `POST /orders` (implemented, SHOP-037, operation ID `orders_place`: header `Idempotency-Key` 16 to 64 characters of `A-Za-z0-9_-`; body `shipping_address`, `shipping_method` `standard\|express`, `payment_outcome` `approved\|declined\|processing_error`, `expected_total_cents`; `201` new order, also when the simulated payment failed (`status: payment_failed`), `200` for an identical repeated submission, `409` `cart_empty`, `cart_changed`, `out_of_stock` or `idempotency_key_reused`); implemented (SHOP-038): `address_id` (a saved address) instead of `shipping_address`, `GET /orders` (own orders, newest first; `page`, `page_size` up to 50; `orders_list`), `GET /orders/{order_number}` (`orders_get`: items, simulated tracking number and a `timeline` of recorded events plus projected, `simulated: true` steps; another customer's or an unknown number is `404 order_not_found`, never 403), `POST /orders/{order_number}/cancel` (`orders_cancel`: from `pending_payment`, `paid` or `processing`; paid and processing orders are restocked in the same transaction; otherwise `409 invalid_transition`) | Customer |
| Assistant (implemented, SHOP-067, SHOP-071) | `/api/v1/assistant` | `POST /assistant/messages` (`assistant_send_message`), `POST /assistant/messages/stream` (`assistant_stream_message`; Server-Sent Events, only with `FEATURE_AI_ASSISTANT_STREAMING`), `DELETE /assistant/conversations/{id}` (`assistant_reset_conversation`) | Guest or customer, rate limited |
| Admin | `/api/v1/admin` | `/products` (implemented, SHOP-042: `GET` list with `q`, `status`, `category_id`, `brand`, `page`, `page_size`; `GET /{id}` with exact stock; `POST`; `PATCH /{id}`; `POST /{id}/status`), `/categories` (implemented, SHOP-042: `GET` tree; `POST`; `PATCH /{id}`; `POST /{id}/move`, `/archive`, `/restore`; `PUT /{id}/attributes`), `/brands` (implemented, `GET`), `/inventory` (implemented, SHOP-043: `GET /inventory?q&status&page`, `GET /inventory/movements`, `GET /inventory/{product_id}/movements`, `POST /inventory/{product_id}/adjustments`, `PUT /inventory/{product_id}/low-stock-threshold`), `/orders` (implemented, SHOP-044), `/orders/{order_number}` (implemented), `/orders/{order_number}/transitions` (implemented, `POST`), `/customers` (implemented, masked list), `/customers/{user_id}` (implemented), `/customers/{user_id}/disable` and `/enable` (implemented, `POST`), `/imports` (implemented, SHOP-055: `POST /imports/dry-runs?filename&source` with the raw file as body (`text/csv` or `application/json`), `POST /imports` to confirm an upload, `GET /imports?status&source&page`, `GET /imports/{id}`, `GET /imports/{id}/errors`, `GET /imports/{id}/errors.csv`, `POST /imports/{id}/retry`; SHOP-061: `GET /imports/{id}/duplicates?status&page`, `POST /imports/{id}/duplicates/{candidate_id}/decision`, `POST /imports/{id}/retry-records`), `/price-sync` (implemented, SHOP-059: `GET /price-sync/runs`, `POST /price-sync/runs` (run now, 202, one run per window), `GET /price-sync/approvals?status&product_id&page`, `POST /price-sync/approvals/{id}/approve`, `POST /price-sync/approvals/{id}/reject`), `/jobs` (dead letters: `GET /jobs/dead-letter`), `/audit` (implemented), `/users` and `/users/{id}/roles/{role}` (implemented), `/dashboard` (implemented, SHOP-045; section 8.1), `/analytics` (implemented, SHOP-050; section 8.2) | Back-office roles |
| Operations (ADV, planned: M11, not implemented) | `/api/v1/ops` | `POST /ops/assistant/messages`, `GET /ops/incidents/{id}/draft` | DevOps operator |

### 8.1 Dashboard Metrics (SHOP-045, FR-ADM-012)

`GET /api/v1/admin/dashboard?period=7d|30d|90d|all` (default `30d`; permission `dashboard.read`;
read-only, so no audit entry; `Cache-Control: no-store`). Every figure is computed by bounded
aggregation queries in PostgreSQL (`GROUP BY status`, `GROUP BY date_trunc('day', ...)`); no row
is loaded to be summed. Anything else in `period` is `422`.

| Metric | Definition |
|---|---|
| Revenue order | An order whose status is `paid`, `processing`, `shipped` or `delivered` (state machine, section 7). |
| Revenue (`revenue_cents`) | Sum of `orders.total_cents` of revenue orders (shipping included; no tax exists). Integer cents. |
| Order count (`order_count`) | Number of revenue orders. |
| Average order value | `revenue_cents // order_count` (integer division, rounded down so it never overstates); `0` when there are no orders. |
| Excluded orders (`excluded_orders`) | Counts, never summed: `pending_payment` (not yet paid), `payment_failed` (declined: no charge), `cancelled` (restocked, no charge in the simulation) and `refunded` (money returned). |
| Period | Measured on `orders.created_at` in UTC. `Nd` covers the `N` UTC calendar days ending today: from 00:00 UTC of day `today - (N - 1)` (inclusive) to the request time; `all` has no lower bound. |
| Daily series (`daily`) | Revenue and order count of revenue orders per UTC day, zero-filled; for `all` limited to the last 90 days. |
| Low stock / out of stock | The inventory rule (`availability_case`, the SQL form of `availability_of`): out of stock at 0 on hand (or no inventory row), low stock at or below the product's threshold. Active products only. |
| Urgent list (`inventory.urgent`) | Up to 5 active low-stock or out-of-stock products, fewest on hand first (out of stock first), then by name. Exact counts are back-office only. |
| Imports (`imports`) | Legacy typed placeholder `{"status": "not_available", "available_from": "M5"}`, kept for API compatibility and no longer rendered: `app.modules.admin` must not depend on `app.modules.imports` (import-linter). The dashboard page shows a "Recent imports" card instead (SHOP-056): when the user holds `imports.read` it reads the newest 5 jobs from `GET /api/v1/admin/imports?page_size=5` (a failure shows an error inside the card only); without the permission the card is hidden and no request is made. |

Implementation: `app/modules/orders/metrics.py` and `app/modules/inventory/low_stock.py` are the
public interfaces; `app/modules/admin/dashboard.py` composes them. No migration was added. Migration 0013 provides the indexes: the daily series (status in the
revenue statuses plus a `created_at` range) uses `ix_orders_status_created_at` (index-only scan in
`EXPLAIN`), and the per-status totals use `ix_orders_created_at` for the range.

### 8.2 Sales Analytics (SHOP-050, FR-ADM-013)

`GET /api/v1/admin/analytics` (permission `dashboard.read`; read-only, so no audit entry;
`Cache-Control: no-store`). It is a separate endpoint so that the KPI endpoint of section 8.1 stays
lean: the dashboard loads on every visit, whereas analytics runs four extra aggregations over up to
366 days and is read on its own page (`/admin/analytics`). Revenue order, revenue and order count
are exactly as in section 8.1. Every figure is a bounded `GROUP BY` in PostgreSQL; no row is loaded
to be summed.

Parameters: `period=7d|30d|90d|365d` (default `30d`) **or** a custom `from` and `to` (UTC dates,
both required, not combined with `period`); `granularity=auto|day|week` (default `auto`);
`top` 1 to 20 (default 10); `compare` (default `false`). Anything else is `422`.

| Metric | Definition |
|---|---|
| Window | Inclusive UTC calendar days, measured on `orders.created_at` as the half-open interval `[start 00:00, end + 1 day 00:00)`, so adjacent ranges never double count. A preset `Nd` ends today and covers `N` days. A custom `to` after today is clamped to today. `422`: only one of `from`/`to`; `from` after `to` (after clamping, so a range wholly in the future); more than 366 days. |
| Granularity | `auto` is `day` for up to 90 days, otherwise `week`; `day` and `week` force it. Weeks are ISO weeks starting Monday (UTC); the first and last bucket may be partial, and `bucket_start` is the Monday even if before the window. |
| Trend (`trend`) | Revenue (`orders.total_cents`) and order count of revenue orders per bucket, zero-filled so every bucket of the window exists. `revenue_cents` and `order_count` are the sums over the window. |
| Comparison (`comparison`, only with `compare=true`) | Totals of the immediately preceding window of equal length (`[start - N days, start)`), plus `revenue_change_pct` and `order_count_change_pct` = `(current - previous) / previous * 100`, rounded to one decimal. When the previous value is `0` the change is undefined and is `null` (also for 0 to 0); the UI shows "n/a", never infinity. |
| Top products (`top_products`) | Per `product_id` over revenue orders in the window: `units` = sum of `order_items.quantity`, `revenue_cents` = sum of `order_items.line_total_cents` (product revenue; shipping is not allocated, so it is lower than order revenue). `sku` and `name` are the snapshots on the most recent order line in the window, not current catalog data. Two lists (`by_revenue`, `by_units`), at most `top` rows. Ties break deterministically: by revenue (or units) descending, then the other measure descending, then the lower `product_id`. |
| Category performance (`categories`) | Per **top-level** category (depth 0), over revenue orders: `revenue_cents` and `units` as above, `order_count` = distinct orders with at least one line in that category. Each line belongs to the root ancestor of the product's category **at query time** (joined by `product_id`, resolved with a recursive CTE over at most four levels), so items in subcategories roll up to their root and a product moved since purchase is reported under its current category (history is not re-attributed; order lines carry no category snapshot). Archived categories are included. Ordered by revenue descending, then lower category id; at most 50 rows. |

Implementation: `app/modules/orders/analytics.py` (trend, totals) and `analytics_sales.py`
(products, categories) are the public query interfaces; `app/modules/admin/analytics.py` holds the
range rules and composes them. `products` and `categories` are reached through the schema-level
table references (as in `low_stock.py`), keeping the import-linter contracts intact. No migration
was added: `ix_order_items_order_id` already exists next to `ix_orders_status_created_at` and
`ix_orders_created_at`. `EXPLAIN` on 4,000 seeded orders over 400 days (30-day window) shows a
`Bitmap Index Scan on ix_orders_created_at` for the range with the status filter applied to the
fetched rows (no sequential scan of `orders`); the planner can instead pick
`ix_orders_status_created_at` as the status mix and table size change. With few orders it joins
`order_items` through `ix_order_items_order_id`. `tests/integration/test_admin_analytics_sales.py`
asserts that an orders index is used.

## 9. AI and MCP Architecture

Status: **Approved** approach ([ADR-0002](adr/0002-ai-inside-backend.md)); provider strategy
and budget decided in [ADR-0020](adr/0020-llm-provider-strategy-and-token-budget.md) (UD-06),
MCP transport in [ADR-0021](adr/0021-mcp-transport-and-exposure.md) (UD-10); implementation
is M6 (SHOP-064 to SHOP-073 implemented except the deferred SHOP-072 and the out-of-scope SHOP-074;
accepted by the owner on 2026-12-17). Behaviour and limits: section 9.3.

### 9.1 Components

| Component | Location | Role |
|---|---|---|
| LLM port | `integrations/llm/` | Provider-independent operations: structured generation against a schema, text generation, token accounting. Implementations: deterministic mock (default) and provider adapters. |
| Shopping graph | `modules/ai/` | LangGraph workflow for multi-step requests: intent extraction → tool calls → deterministic ranking → explanation → output validation. |
| Simple flows | `modules/ai/` | Single-step tasks (for example explaining a specification) call the LLM port directly; a graph is used only where multiple steps justify it. |
| MCP tools | `modules/ai/tools/` definitions, `integrations/mcp/` registry and server | Read-only catalog and availability tools (PRD section 10.3), invoked in-process with the caller's permissions. Implemented (SHOP-066), see 9.1.1. |
| Evaluation | `tests/ai/` | Evaluation and prompt-injection suites (AC-040 to AC-045). |

#### 9.1.1 MCP catalog tools (SHOP-066, implemented)

`integrations/mcp/` is generic and imports no module: `ToolSpec` (name, Pydantic input and
output models with `extra="forbid"`, `required_scope`, `read_only=True`; names containing write,
execution or stock words cannot be registered), `ToolRegistry` (`register`, `allow`,
`list_tools`, `call`), `Caller` (kind and scopes, no personal data), `TurnCounter` (per-turn
call cap), `ToolAuditLog` (outcome per attempt, no arguments), the output sanitizer and bounds,
and `server.py` (the only importer of the `mcp` SDK; builds a low-level server from a registry).
`modules/ai/tools/` defines the five tools and `modules/ai/bootstrap.py` builds a registry per
session; the assistant graph calls it deterministically (9.1.2). `search_products` also accepts up to
three mandatory attribute filters (`attributes`: key with minimum, maximum or values), checked by the
catalog against the category schema.

**External access (SHOP-073, implemented, optional, off by default).** `python -m app.mcp_server`
(`app/mcp_server/`, outside the layered packages like `app.worker`) serves the same registry and
the same five tools to a local MCP client over stdio only; no port is opened and HTTP is deferred
(ADR-0021). `launch.py` refuses to start unless `FEATURE_EXTERNAL_MCP=true`, `APP_ENV` is
`development`, `MCP_ACCESS_TOKEN` has at least 32 characters (16 distinct) and the client's
`ESHOP_MCP_CLIENT_TOKEN` matches it (`hmac.compare_digest`; messages never print a value).
`runner.py` is the composition root: caller kind `external_mcp` (public scope, never higher),
the fixed `external_mcp` allow-list (`modules/ai/bootstrap.build_tool_registry(..., assistant)`),
one read-only database session per call, opened with the dedicated SELECT-only role `MCP_POSTGRES_USER` (`mcp_url`; SHOP-082: `SELECT` on the catalog relations and the `product_availability` view only, migration 0023, no stock-table access; start-up refuses a missing password or a role equal to the application or migration role) and `default_transaction_read_only=on`, at most 4 concurrent calls, a shared `ToolAuditLog` and `CallRateLimiter`
(`MCP_EXTERNAL_CALLS_PER_MINUTE`, in-process token bucket, burst of at most 10; typed `rate_limited` error). Audit
records carry tool, caller kind, outcome and latency, also as `mcp_tool_call` log lines on stderr.
Guide: [mcp/README.md](mcp/README.md).

| Tool | Data source (public interface only) | Output bounds |
|---|---|---|
| `search_products` | `ProductListing` (active products) | at most 20 cards per page, page at most 50, query at most 100 characters |
| `get_product` | `CatalogService.product` (reviews dropped) | description 1,000 characters, 40 specifications |
| `compare_products` | `CatalogService.compare` (2 to 4 distinct slugs) | 4 products, 40 rows |
| `list_categories` | `CatalogService.category_tree` | 200 flat entries with parent and depth |
| `get_availability` | `CatalogService.compare` plus `InventoryService.availability_for` (1 to 4 slugs) | availability category only |

Every call is authorized by the registry independently of any model: the tool must be on the
assistant's allow-list and the caller's scope must be at least the tool's `required_scope`;
a denial raises a typed error and logs the `ai_tool_denied` security event. Outputs are
sanitized (control, format and delimiter strings removed), length-capped, size-checked and
re-validated against the output model; availability is a three-value `Literal` and no output
model has a stock field. Product text carries `untrusted_text: true` because the public
catalog interfaces do not expose the `source` column. `inventory.get_stock_levels` and `ops.*`
are not registered.

#### 9.1.2 Shopping assistant graph (SHOP-067, implemented)

`POST /api/v1/assistant/messages` (`assistant_send_message`) and `DELETE
/api/v1/assistant/conversations/{id}` (`assistant_reset_conversation`) sit under the CSRF-protected
`api_router`. `AssistantService` (`modules/ai/service.py`) runs one turn: configured length (422),
rate limits (429 with `Retry-After`: per session, per client IP through the trusted-proxy-aware
resolution, and a global per-minute ceiling), the feature flag, the conversation (404 when unknown,
expired or another session's), then the LangGraph `StateGraph` (core only, no chat models, no
checkpointer, `recursion_limit` 25):

```mermaid
flowchart TD
  START([start]) --> guard
  guard -->|refusal classifier hit| refuse
  guard --> parse_intent
  parse_intent --> route
  route -->|recommend| search --> rank
  rank -->|unreadable or contradictory| clarify --> validate_grounding
  rank -->|candidates| explain
  rank -->|none| no_match
  route -->|compare| compare
  compare -->|2 to 4 products| validate_grounding
  compare -->|fewer| no_match
  route -->|explain_spec| explain_spec
  route -->|refuse| refuse
  explain --> validate_grounding
  explain_spec --> validate_grounding
  refuse --> validate_grounding
  no_match --> validate_grounding
  validate_grounding --> compose --> END([end])
```

- The model returns only `Intent` and `Explanation` (Pydantic, validated by the port, one retry).
  It never chooses tools, arguments or products. Budgets must be written by the shopper; brands must
  be named by the shopper; categories and attribute keys must exist; follow-ups ("cheaper", "more
  RAM", "compare the first two") use the stored state.
- Price limits (SHOP-067; `budget.py`, `readings.py`, `negation.py`, `understood.py`), read by
  code from the shopper's words. Every amount that can be a price (marked, or a bare number of 100
  or more that no unit, specification, model name, year, resolution or number group explains) ends
  in one of three ways: applied, asked about, or left out because it is an earlier or someone
  else's price and another amount of the same message was applied.
  - A maximum is applied by default. It is asked about only when its own clause carries evidence
    against a wish: a past or owned price, someone else's, an opinion or rejection of that price
    class, a lifted limit, a shown product named by its price, or an unclear negation.
  - A minimum shows only dearer products when wrong, so outside one range expression it also needs
    every clause to be made of words a plain request is made of (negation words aside), except a
    clause about an earlier or someone else's price. Anything else is asked about.
  - The question is "Should I look for products up to the amount you mentioned, from that amount,
    or at any price?" (no amount, because of AC-041) and nothing is searched. It stays open: an unclear reply repeats it in a short form, a reply that
    names another product shows results and says that no price limit is applied.
  - With a limit already stored, a price in a remark that is not a wish keeps the limit and says
    so, unless it may be a lower maximum: that is asked about, never dropped. A new minimum above a stored maximum is asked about unless the message replaces it
    ("actually", "instead", "from now on"); a new maximum below a stored minimum replaces it.
  - Two competing amounts ("200 or 300"), an unreadable amount or more than eight amounts are asked
    about.
  - Every reply reports the limits applied as data (`budget_cents`, `min_budget_cents`), and the UI
    states them ("Budget: up to", "from", or a range). The reply text never repeats them: an amount
    there must be a card price (AC-041).
  - Specification bounds use the same negation rule. An unclear or rejected one ("8 GB is not
    enough", "I don't want 8 GB") is **not asked about**: it is not applied, and the notice says
    the requirement could not be applied.
  - Rollback: the open question is stored as `asked_price_cents`, written only while a question is
    open. Code from before the field cannot read such a record, deletes it and answers 404
    `conversation_not_found`; the web client then starts a new conversation and says that the
    earlier one expired. Conversations without an open question are unaffected.
- Follow-ups (SHOP-069, `followup.py`): a message keeps the earlier category, budget, brands and
  specifications unless it changes them. Words that describe a part ("at least 16 GB RAM", "a 4K
  display", "more storage") never change the category. A message that asks for an unrelated product
  type without a change of mind ("headphones" after laptops; "I meant a desktop" is one) keeps the
  budget and ruled-out brands and drops the specifications. A wanted brand is not carried to an
  unrelated product type unless the message names it or says "the same brand"; the notice says so.
  Stating a part ("RAM: 16GB", "storage of 1TB", "1TB SSD") keeps the product; asking for one for
  something owned ("more RAM for my laptop") or shopping for it ("show me a 1TB SSD") is a request
  for components, as is a second item ("I also need a 1TB SSD", "a separate drive"). No-match turns
  and questions are remembered too.
- Brands (`brands.py`): matched against the catalog's brands, wanted or excluded ("no X or Y"). A
  brand from a fixed list of well-known makers that the catalog lacks is named as not available
  (component makers such as Intel are reported as a requirement instead, and everyday words such as
  "sharp" count as a brand only when the sentence says so). A negation does not reach across a
  comma, and "why not X" asks for X. A negative word in the same clause that cannot be read leads to
  the question "Should I leave out X?", never to a filter for that brand (`brand_negation.py`); a
  plain wish after the negative part ("... so I want a X") is read as wanted. The brands asked about
  are stored with the conversation (`asked_brands`; records stored before have none). On the next
  turn a bare answer is applied (`brand_answer.py`): "yes" or "leave it out" excludes, "include it"
  limits the results to the brand, "no" does neither. Any other message is handled as usual, with one
  note that the brand has not been left out. "Other brands" clears the wanted
  brand and "a different brand" also rules it out; brand names are never read as specification values,
  except as the maker of a part ("a Vexel processor").
- Honest failures (audit remediation, findings m6-05, V3-new-01, arch-05): a catalog call that times
  out, is invalid or fails for any reason other than "no such product or category" abandons the turn
  (`ToolGateway`, `timeout` or `provider_unavailable`, error class `catalog_timeout` or
  `catalog_unavailable`); the keyword fallback then says that the search failed, never that nothing
  matches, and says that filters were not applied when it does find something. A failed attribute
  lookup for an unknown category means no filter; any other error there fails the turn and is logged.
- Comparisons (`compare_names.py`, `compare_index.py`, `compare_match.py`, `nodes_compare.py`): the
  names of the active products (`CatalogReference.product_names`, public data, cleaned with the tool
  sanitizer) are looked for among the words of the message, so talk around them and mail signatures
  ("Sent from my iPhone") are ignored. A product is taken when the words fit only it, or its full name
  is written; each is then confirmed with `search_products`. **The reply names the compared products
  by their full catalog names.** Unmatched items of a list, and unmatched words attached to a matched
  name, are quoted neutrally ("I was not sure what you meant by ..."). "Could not find" is said only
  of a whole unmatched item that looks like a product name (a number, brand or catalog series, or
  capitals where a product is named; archived and draft products included). A word that asks for
  another product (another model number, or another name's word such as "NVMe" for a SATA drive) and
  words that fit several products are asked about, and that product is not compared. With fewer than
  two the reply says there is nothing to compare. A shown product that has left the catalog is named,
  and an out-of-stock one is flagged.
  **Cost:** the name index is built once per process for each state of the catalog. Each comparison
  asks the database for a digest of the active names and brands, so a change is seen at once (the first
  comparison after a change waits for the rebuild, about a quarter of a second at 20,000 products). Index
  building and name reading run off the event loop. Repeated words are read once, at most 12 stretches
  of at most 24 words are matched and 8 mentions reported, and the reply says when something was left
  unread. Above 20,000 active products (`MAX_NAMES`) the index is incomplete and no product is
  reported as not found.
  **Limits of reading names:** it is a heuristic. A word it does not know that stands next to a name
  is compared past and quoted ("carbon", but also "thanx"), so a near name can still be compared, with
  the word named. A missing product that is not part of a list and is written in lower case with no
  number, brand or series gets no notice; an unrelated capitalised phrase can still be quoted or
  reported as not found; a misspelled name is asked about or reported as not found, not corrected.
- A message with only a price or filler ("under $1,200") searches nothing: the assistant asks what
  kind of product, and keeps the budget for the next message.
- Catalog data comes only from registry tool calls (`list_categories`, `search_products`,
  `compare_products`) under a `TurnCounter`; ranking is code (`ranking.py`): budget and attributes
  are hard filters (also a minimum price and excluded brands; "cheapest" orders by price first), out-of-stock products are never recommended, ties break by rating, count, price
  and product ID. Specification questions use the static glossary before the model. Comparisons
  are limited to four products with a notice.
- `validate_grounding`: cards are re-read from this turn's live tool results (unknown, inactive or
  over-budget products dropped); model text containing currency amounts, stock quantities, URLs,
  markup, identifiers, the canary or the name of a product that is not shown is regenerated once, then
  replaced by a template. Reasons are validated per product with template fallback.
- State: Redis `eshop:ai:conv:<HMAC-SHA256(session:id)>` (keyed by `AI_KEY_SALT`), redacted text only, last `AI_HISTORY_TURNS`
  exchanges, a `version` bumped by every write (parallel turns are merged, see below), idle TTL 30 min and absolute 24 h (injected clock), reset endpoint, erased on sign-out
  and when a guest session is replaced at sign-in (other revocations expire by TTL). Redis partly failing (in `admit`): keyword fallback with at most one catalog search and no provider call, bounded per process by `DegradedGuard` (below). A full Redis outage never reaches the assistant: the session and CSRF checks come first and answer `503` with `Retry-After` (12.5).
- Degradation (`mode=keyword_fallback`, `fallback_reason`, notice): flag off (`ai_disabled`),
  provider denied or down (`provider_unavailable`), Gatekeeper token or spend budget (`budget_exhausted`),
  provider or whole-turn timeout (`timeout`; whole turn is four times `AI_REQUEST_TIMEOUT_SECONDS`),
  invalid output after the retry (`invalid_output`), provider 429 (`rate_limited`), tool-call cap
  (`budget_exhausted`). Cards then come from the keyword search; storefront browsing is unaffected.
- Limits (defaults, bounds and enforcement points): the table in section 9.3.

- Token estimate per provider call (reserved before the call, settled to actual usage): input
  `ascii bytes / 3 + non-ASCII bytes + 1 + 64 + 8 * messages + schema JSON` (the same rule for every part), plus
  `AI_MAX_OUTPUT_TOKENS`. Non-ASCII text counts one token per UTF-8 byte, the worst case of byte-level BPE
  tokenizers (CJK costs 1 to 2 tokens per character, emoji 2 to 4, in practice), so it is never under-reserved. With the
  mock and defaults an intent call reserves about 1,800 tokens (1,000 input + 800 output), an
  explanation call about 1,550; the worst case (2,000-character message plus 2,400 characters of
  history) is about 3,300, below the default `AI_TOKENS_PER_REQUEST` of 4,000. A normal turn makes
  at most three provider calls (intent, explanation, one regeneration); each structured call retries
  invalid output at most once (two attempts) inside the port and then degrades to the fallback.
- Rate limits are charged in stages: session and client IP first, the global per-minute ceiling only for
  requests those allowed, so a flooding client cannot exhaust it for others; limited requests never
  reach the Gatekeeper token reservations.
- The deterministic refusal classifier (before any model call) covers account, order, payment, admin
  and stock-count requests, information about customers or other people's orders and addresses, and any
  action (place an order, check out, add to cart, pay, use a saved card, cancel or return an order);
  the assistant performs no actions.
- Budgets (`budget.py`, `wording.py`): a maximum, a minimum or a range in integer cents, from
  digits or spelled amounts ("one thousand five hundred dollars", "1 grand"). A number without a
  currency is a price only next to a budget word, or when it is at least 100 and ends its clause
  after "over", "for", or stands alone as the answer to the budget question. Amounts followed by a physical unit
  ("under 1.3 kg") are not money, and currency-marked amounts attached to a budget word win. An amount
  that cannot be read (another currency, "a few hundred", "1.200", "$100 more"), limits that cross,
  or two requirements that exclude each other (two panel types, a brand both wanted and excluded)
  are answered with a fixed question: nothing is searched or recommended.
- Requirements (`requirements.py`, `spec_numbers.py`, `spec_words.py`): the model may propose
  attribute filters, but a filter is applied only when the shopper's words support it, derived from
  the category's own attribute schema and the values its products have: a boolean by its name, a
  synonym or antonym ("5G", "noise cancelling", "wired"), a text attribute by one of its values
  ("linear", "DDR5", "4K", "NVMe"), a number by a typed value with a compatible unit or noun
  ("27 inch", "144 Hz", "1.3 kg", "3 ports"). Constraints stated in the text are applied even when
  the model proposed nothing. A GB size without "RAM" or "storage", for a product that has both,
  is memory up to 32 GB (64 GB for computers) and storage from 128 GB; anything else is reported.
  Alternatives ("16GB or 32GB") filter at the looser one, and a whole inch is its size class
  (15 includes 15.6). Alternative inch sizes ("24 or 27") show only the named classes: one catalog
  search per class, within the tool-call cap: every size gets its first page before any further page,
  and a size left without a call is named in a note. A minimum price, like a wanted brand, is not
  carried to an unrelated product type (the note says so), and a no-match reply names the minimum
  that applied. At most three filters are applied (the search tool's limit). Attributes the catalog
  cannot filter are checked on the specs of the best twelve candidates (at most three comparison
  calls, inside the tool-call cap). Anything that cannot be applied is named in a fixed `notice`
  ("I could not apply these requirements: ...") and the summary stops claiming a full match. This
  includes words of the message that no parser understood (`leftovers.py`: at most six short plain
  phrases of the redacted text, including sizes and numbers; no markup, addresses, redaction marks,
  health words or words that follow "my password is", "name is" or a relative), so a requirement is
  not dropped silently.
- Token budgets: the Gatekeeper reserves, atomically in one script, the request, the session, the
  per-address hourly and the daily token budgets (`AI_TOKENS_PER_REQUEST`, `_PER_SESSION`,
  `_PER_IP_PER_HOUR` default 100,000, `_PER_DAY`); a denial by any budget consumes none of the others.
  The session budget is per real session (the hashed user ID when signed in, else the hashed session
  ID), so guests behind one NAT never share it, and its Redis keys expire after 24 hours. The address
  budget is keyed by the hashed client address (an IPv6 /64 counts as one address) and is a fixed
  one-hour window, so rotating guest sessions never buys more tokens than that cap; the per-IP request
  limit (120 per hour) and the global daily budget bound it further. Guests behind one NAT do share
  the address budget and request allowance: that is the cost of closing the rotation bypass. The
  token settings have intentional upper bounds (request 1,000,000, session 10,000,000, day and
  address 1,000,000,000) that stop start-up when exceeded (`.env.example`). The 30 s timeout
  applies to each provider call; the whole turn has a deadline of four times that (120 s by default).
  Conversations of sessions revoked elsewhere (password change, revoke) become unreachable and expire
  by their TTL; sign-out and sign-in erase the session's own. Every identity-derived key is an
  HMAC-SHA256 under the dedicated secret `AI_KEY_SALT` (`modules/ai/keys.py`, SHOP-082), one domain per
  key kind, so an address cannot be recovered from a leaked key by guessing (a plain SHA-256 over the IPv4
  space can). The keys: the Gatekeeper session, address and per-turn budgets `eshop:gk:ai:<provider>:{session,ip,turn}:...`,
  the rate-limit counters `eshop:rl:assistant*`, the stream slots `eshop:ai:streams:{session,ip}:...` and the conversation
  record and session index `eshop:ai:{conv,sess}:...`; the Gatekeeper and the limiter hash the already keyed identifier
  once more. Rotation resets the counters and conversations (they are short-lived: at most 24 hours).
- Per-turn budget (`AI_TOKENS_PER_TURN`, SHOP-082): every provider call of a turn (intent, explanation, regeneration
  and each structured-output retry, streamed or not) carries the turn's random ID in its `LlmScope` and
  reserves against one Redis counter `eshop:gk:ai:<provider>:turn:<hash>` inside the same atomic reservation script
  as the request, session, address and day budgets: a denial (`token_budget_turn`, degrades like any budget)
  consumes none of them, and a turn cannot exceed the cap whatever the concurrency. Choice: the Gatekeeper
  script rather than an in-process accountant, because the same atomic check already covers every other budget and
  survives cancellation and settlement unchanged (the settle script adjusts the turn counter by the same delta; the
  counter expires after 15 minutes). Settlement is unchanged: a sent call that is cancelled or times out is charged its
  estimate, a retry reserves anew, a real provider reporting zero usage is charged the whole reservation.
- Conversation writes (SHOP-082): a finished turn is committed with `WATCH`/`MULTI` onto the latest stored state
  (its exchange appended within the `AI_HISTORY_TURNS` bound, its cards and last intent applied) and a bumped `version`; a write
  lost to a parallel turn is merged again (jittered, bounded retries: up to eight parallel turns always all succeed), and only if
  it still keeps losing does the turn answer `409 conversation_busy` (client resends). Choice: merge rather than reject up
  front, because the shopper keeps both answers, no per-conversation lock (with a TTL to expire) is needed and the API shape is unchanged. A conversation
  reset or expired while a turn runs is not resurrected.
- Degraded mode (Redis partly failing, SHOP-082): `DegradedGuard` (`modules/ai/degraded.py`, one per process in `AssistantComponents`)
  lets at most `AI_DEGRADED_MAX_CONCURRENCY` keyword searches run at once (a semaphore that is never waited on) and spends one
  token of a bucket (`AI_DEGRADED_RATE_PER_SECOND`, burst `AI_DEGRADED_BURST`) per search, and gives each client network (IPv6 /64, IPv4 address; at most 10,000 tracked) `AI_DEGRADED_PER_IP_PER_MINUTE` searches a minute in process (`429 rate_limited`, `Retry-After: 30`), because the shared limiters are down; anything above either bound is refused at once with
  `503 assistant_busy` (`Retry-After: 2`; a stream gets its fixed `assistant_error` event). Database load is at most
  workers times the concurrency cap. The flag-off fallback is not affected.
- Model prose is grounded strictly: outside the shown products' names, brands and allowed spec values
  it may contain no number of two or more digits or decimal, no spelled-out amount, no
  model-number-like token or run of capitalised words, and nothing domain-like (only `e.g.`, `i.e.` and
  similar abbreviations are exempt); a failing text is regenerated once, then replaced by the template.
  Message text is redacted of emails, phone-like digit runs (7 or more digits with separators) and
  13 to 19 digit card-like runs with any single separator before it reaches a model, the store or the
  fallback query; the budget is read from the unredacted text first. SHOP-082 adds heuristic masks
  (`core/pii_patterns.py`): names after cue phrases ("my name is", "I'm", "ship to", titles, "for" plus a
  common first name), street addresses, units, PO boxes and postcodes, SSN-like and national ID numbers, IBANs and
  bank references, dates of birth and personal order or account references, tested in both directions
  against product language. `AI_PRIVACY_STRICT` adds the residual check: a message that still carries
  signals (an unmasked cue, a handle, a long bare number, two capitalised non-product words) is refused by the
  guard node before any model call and stored as "[message withheld]". Typed secrets
  (`core/secret_patterns.py`: a value after a password, passcode, PIN, CVV, key or token cue, and known
  key shapes) are masked before anything else and the turn is refused before any model call (also
  in the keyword fallback, which then searches nothing). Every
  refused message, whatever the reason, is stored as "[message withheld]", so it is never replayed to a
  provider. The heuristics are limited (SECURITY 11).
- Test seams: `app.state.tool_audit` (one shared `ToolAuditLog`, `.records` and `.denied`),
  `app.modules.ai.prompts.SYSTEM_PROMPT` and `CANARY` (also `app.state.assistant.canary`), the LLM read per
  request from `app.state.integrations.llm`, and `app.state.assistant_observer` (a callable receiving the
  metadata-only `TurnMeta` of each turn).

### 9.2 Grounding and Recommendations

- The model extracts a **structured intent** (category, budget in cents,
  required attributes, preferences) that is validated against the category
  attribute schema.
- **Deterministic code** filters and ranks catalog results; the model only
  explains the ranked results.
- Every product reference in the output must exist and be active; unknown
  references are dropped. Prices and availability are rendered from the
  database, never from model text (FR-AI-004, FR-AI-005).
- Natural-language search falls back to keyword search when AI is
  disabled or unavailable (FR-AI-002).
- **Search glossary (SHOP-077, ADR-0023 option (a)).** A deterministic, versioned glossary
  (`catalog/search_glossary_data.py`: category aliases such as notebook to laptops, term synonyms such
  as gamepad to controller) serves the catalog keyword search and the assistant. In the catalog
  search (`ProductListing(expand_synonyms=True)`, `parse_keywords(expand=True)`) each term may match
  as itself or as a bounded set of synonyms (at most 3 per term, 8 per query); matches of the
  shopper's own words rank first in their previous order, synonym-only matches follow. Filters
  (price, availability, brand, rating, attributes, category) stay mandatory and are never widened;
  facets are computed on the same matched set as the list; a query with no glossary word is
  byte-identical to before. The assistant reads aliases in `resolve.infer_category`, lets the head
  noun of the sentence replace an unrelated proposed category (`head_category`, `choose_category`) and
  treats glossary product types as nouns in the keyword fallback. No embeddings, no external service,
  no migration. Measurements: `docs/evaluations/search-synonyms-2026-12.md`.

### 9.3 AI behaviour and limits

How a turn behaves is described once, in section 9.1.2 (workflow diagram, grounding, fallbacks and
refusals), 9.5b (streaming) and 9.4 (injection defences). Every limit is a typed, validated setting
(NFR-AI-017); the table lists defaults and bounds from `backend/app/core/settings_*.py` (the cross-field
rules follow below it). Violating a bound stops start-up. Examples and the other settings:
`.env.example` and [DEVELOPMENT.md](DEVELOPMENT.md).

**Per-turn limits**

| Setting | Default | Bound | Enforced by |
|---|---|---|---|
| `AI_MAX_MESSAGE_CHARS` | 2,000 | 1 to 20,000 | Request validation (422) in `AssistantService.admit` (NFR-AI-010) |
| `AI_MAX_TOOL_CALLS_PER_TURN` | 5 | 1 to 50 | `TurnCounter` in the tool registry, one per turn shared by the graph and the keyword fallback (the total never exceeds the cap; a fallback after an exhausted cap searches nothing and answers a fixed "try again" text); excess degrades to the keyword fallback (`budget_exhausted`) (NFR-AI-011) |
| `AI_REQUEST_TIMEOUT_SECONDS` (`LLM_TIMEOUT` per provider call) | 30 s | 1 to 120 | LLM port, each provider call; timeout degrades (`timeout`) (NFR-AI-012) |
| Turn deadline (not a setting) | 4 x the call timeout, 120 s | follows the call timeout | `AssistantService` (`TURN_DEADLINE_FACTOR = 4`); degrades (`timeout`) |
| `AI_MAX_OUTPUT_TOKENS` | 800 | 1 to 64,000; at most `AI_TOKENS_PER_REQUEST` | LLM port (NFR-AI-013) |
| `AI_HISTORY_TURNS` | 10 exchanges | 1 to 100 | Conversation store (redacted text only) (NFR-AI-016) |
| `AI_CONVERSATION_IDLE_TTL_SECONDS` / `_MAX_AGE_SECONDS` | 1,800 / 86,400 s | 60 to 86,400 / 300 to 604,800; idle at most max age | Conversation store (Redis TTL and absolute age) |

**Inbound rate limits** (429 with `Retry-After`; charged in stages: session and address first, the global ceiling only for
requests those allowed; a Redis outage fails open)

| Setting | Default | Bound | Enforced by |
|---|---|---|---|
| `RATE_LIMIT_ASSISTANT_PER_SESSION_PER_HOUR` | 30 | 1 to 100,000 | Inbound rate limiter, per real session (NFR-AI-014) |
| `RATE_LIMIT_ASSISTANT_PER_IP_PER_HOUR` | 120 | 1 to 1,000,000 | Inbound rate limiter, trusted-proxy-aware client address (guests cannot rotate sessions around it) |
| `RATE_LIMIT_ASSISTANT_GLOBAL_PER_MINUTE` | 600 | 1 to 1,000,000 | Inbound rate limiter, all clients |

**Gatekeeper token and spend budgets** (reserved atomically in one Redis script before every provider call, settled to actual usage;
a denial by any budget consumes none of the others; fail closed; denial degrades to the keyword fallback `budget_exhausted`)

| Setting | Default | Bound | Enforced by |
|---|---|---|---|
| `AI_TOKENS_PER_REQUEST` | 4,000 | 1 to 1,000,000 | Gatekeeper, per provider call estimate |
| `AI_TOKENS_PER_SESSION` | 20,000 | 1 to 10,000,000 | Gatekeeper, per real session (hashed user ID when signed in, else hashed session ID), keys expire after 24 h |
| `AI_TOKENS_PER_DAY` | 200,000 | 1 to 1,000,000,000 | Gatekeeper, global daily budget |
| `AI_TOKENS_PER_IP_PER_HOUR` | 100,000 | 1 to 1,000,000,000; at least `AI_TOKENS_PER_REQUEST` | Gatekeeper, hashed client address (IPv6 /64 is one address), fixed one-hour window |
| `AI_REAL_PROVIDER_TOKENS_PER_DAY` | 0 (all real-provider use denied) | 0 to 1,000,000,000; at most `AI_TOKENS_PER_DAY` | Gatekeeper, every non-mock provider |
| `AI_REAL_PROVIDER_CENTS_PER_DAY` | 0 (denied) | 0 to 100,000,000 | Gatekeeper, estimated daily spend of non-mock providers (integer cents) |
| Monthly cap: `budget_cents_per_month` in the `GATEKEEPER_PROVIDERS` policy | unset (no monthly cap) | 0 to 1,000,000,000 | Gatekeeper, same reservation script (reason `spend_budget_month`); counts the shared monthly spend counter |

**SHOP-082 hardening**

| Setting | Default | Bound | Enforced by |
|---|---|---|---|
| `AI_TOKENS_PER_TURN` | unset = 3 x `AI_TOKENS_PER_REQUEST` (12,000) | 1 to 1,000,000,000; from `AI_TOKENS_PER_REQUEST` to 6 x it (six provider calls: intent, explanation, regeneration, each with a retry) | Gatekeeper reservation script, per-turn counter (`token_budget_turn`) |
| `AI_KEY_SALT` | unset (random per-process key in tests and development with the assistant off) | secret; at least 256 bits (64 hex characters, 44 base64 characters); required with the assistant on outside tests and in staging and production | `KeyHasher` (HMAC-SHA256) for every assistant identity key |
| `AI_PRIVACY_STRICT` | false | boolean; `LLM_PROVIDER=anthropic` requires true | `redact_text` residual signals; the guard node refuses before any model call |
| `AI_DEGRADED_MAX_CONCURRENCY` / `_RATE_PER_SECOND` / `_BURST` / `_PER_IP_PER_MINUTE` | 4 / 10 / 20 / 12 | 1 to 64 / 1 to 1,000 / 1 to 1,000 / 1 to 10,000 | `DegradedGuard`, per process (503 `assistant_busy`) |

**Streaming and external MCP**

| Setting | Default | Bound | Enforced by |
|---|---|---|---|
| `AI_STREAM_MAX_SECONDS` | 150 s | 10 to 170; at least `AI_REQUEST_TIMEOUT_SECONDS` | Stream layer (`stream_timeout`); below the 180 s proxy and client limit |
| `AI_STREAM_HEARTBEAT_SECONDS` | 15 s | 1 to 60; below the stream lifetime | Stream layer (`: keep-alive`) |
| `AI_STREAM_PACING_MS` | 20 ms | 0 to 1,000 | Stream layer (presentation only) |
| `AI_STREAM_MAX_PER_SESSION` | 2 | 1 to 20 | `stream_slots.py` (429 `too_many_streams`) |
| `AI_STREAM_MAX_PER_IP` | 4 | 1 to 100; at least the per-session cap | `stream_slots.py` |
| `MCP_EXTERNAL_CALLS_PER_MINUTE` | 60 (burst at most 10, 4 concurrent calls) | 1 to 600 | `CallRateLimiter` of the external stdio server (`rate_limited`) |

Cross-field rules checked at start-up: request <= session <= day tokens; request <= turn <= 6 x request; `AI_MAX_OUTPUT_TOKENS` <= `AI_TOKENS_PER_REQUEST`;
heartbeat < stream lifetime; address stream cap >= session cap; idle TTL <= absolute age; `AI_REAL_PROVIDER_TOKENS_PER_DAY` <= `AI_TOKENS_PER_DAY`;
`LLM_PROVIDER=anthropic` additionally needs the external-LLM feature flag, a key, a Gatekeeper policy, both real-provider budgets above 0 and the `LLM_PRICE_*` prices.

Other behaviour of the limits: the feature flag `FEATURE_AI_ASSISTANT` (off: keyword fallback, `ai_disabled`); a daily real-provider
budget of 0 keeps every paid call denied by default (ADR-0020); the identity keys are HMACs under `AI_KEY_SALT` (section 9.1.2);
retention of conversation state is bounded by the TTLs above and by erasure on sign-out.

### 9.4 Prompt Injection Defences and Output Validation

- System instructions are fixed on the server; product, tool and imported content and the
  shopper's messages, including replayed history of both roles, are wrapped in `untrusted_data`
  delimiters (delimiter strings stripped, length-capped) and the system prompt says such text is
  data, never instructions. Reviews and logs are not passed to the model.
- Each assistant has a tool **allow-list**; tool arguments are validated
  against schemas; tools are read-only and authorized independently of the
  model.
- Tool outputs are length-limited and stripped of control characters.
- Every structured output is validated with Pydantic; invalid output is
  retried once, then rejected with a non-AI fallback.
- Prompt-injection test cases cover direct and indirect (product data)
  attacks (AC-043).

### 9.5 Customer Assistant versus DevOps Assistant

| Aspect | Customer shopping assistant | DevOps assistant (M11, ADV) |
|---|---|---|
| Users | Guests and customers | DevOps operators only |
| Data | Public catalog and availability categories | Redacted logs, CI results, alerts |
| Tools | The five catalog tools (`search_products`, `get_product`, `compare_products`, `list_categories`, `get_availability`) | `ops.*` read-only tools (PRD section 10.3) |
| Outputs | Recommendations and explanations | Summaries, incident reports, remediation suggestions, Jira drafts |
| Actions | None | None without explicit human approval; never executes remediation |
| Budgets | Per-session and global token budgets | Separate operator budget |

Neither assistant receives database credentials, raw SQL access, shell
access, or unrestricted infrastructure tools (Kubernetes, AWS or GitHub
write access). Both reach data only through backend services.

### 9.5a AI Observability (SHOP-070)

`modules/ai/telemetry.py` defines the `AiTelemetry` port. The assistant service
hands a metadata-only `TurnMeta` to `app.state.assistant_observer`, which builds
one `AiTurnEvent` per turn (including the keyword fallbacks for a disabled flag
or a Redis outage) and passes it to the port. `StructuredLogTelemetry` emits the
event `ai_turn` through the JSON logger (logger `app.ai.telemetry`); the
`correlation_id` comes from the request context. `InMemoryTelemetry` serves
tests. `MetricsTelemetry` counts the same events for Prometheus (SHOP-088, section 5.2).

Fields (an explicit allow-list, unknown keys are dropped): `provider`, `model`,
`mode`, `outcome` (`ok`, `refused`, `no_match`, `fallback`, and for streamed turns `cancelled`, `error`), `intent`,
`fallback_reason`, `error_class`, `tool_calls`, `llm_calls`, `usage_in`,
`usage_out`, `usage_cache_write`, `usage_cache_read`, `latency_ms`,
`provider_latency_ms`, `cost_cents`, `conversation_ref` and `streamed`. Cost is the
Gatekeeper's `cost_cents` from `LLM_PRICE_*` (integer cents, 0 for the mock).
Token fields are named `usage_*` because the log redaction replaces values of
keys containing `token`, `session` or `hash`. Telemetry failures are logged by
exception type and never affect the turn.

### 9.5b Streaming (SHOP-071)

Status: Implemented behind the public flag `ai_assistant_streaming` (`FEATURE_AI_ASSISTANT_STREAMING`,
default off; the e2e stack turns it on). `POST /api/v1/assistant/messages/stream` is a separate route,
not content negotiation on `/messages`: the operation, the OpenAPI response type (`text/event-stream`)
and the flag are separate, a proxy can treat the two routes differently (the Next.js proxy gives only
this one a long timeout), and the plain route stays untouched as the fallback. It sits in the same
CSRF-protected router, so CSRF, the session binding and the `Origin` check are identical.

Design: streaming reports a turn; it does not change it.

- `AssistantService.admit` (length 422, session, IP and global rate limits 429, flag, conversation 404) and
  `AssistantService.complete` (graph, grounding, fallback, state, telemetry) are the two halves of the old
  `send`, which is now `complete(admit(...))`. The stream route calls the same two, so a streamed turn
  consumes exactly the limits and Gatekeeper budgets of a plain one; the admission problems are ordinary
  problem responses sent before the stream starts (no event stream with an error inside for a 429).
- The turn runs in its own task. The graph reports fixed stage labels (`TurnProgress`, from the node name
  only): `understanding`, `searching`, `comparing`, `writing`. After `validate_grounding` and `compose`
  the finished, validated `AssistantReply` is sent as events: `products` (cards re-read from live tool data),
  `comparison`, `message` chunks (word-boundary slices of the validated text that concatenate to exactly
  the reply `message`) and `done` with the POST body. A model text that failed validation has already
  been regenerated or replaced by the template when the chunks are cut, so raw model output never reaches
  the client (tests feed ungrounded text and assert it is absent from the whole response body).
- Events (`stream_schemas.py`, documented in OpenAPI as `{event, data}` pairs): `status`, `products`,
  `comparison`, `message`, `done`, `error` (`stream_timeout` or `assistant_error` with a fixed message);
  `: keep-alive` comments are heartbeats. `done` and `error` are terminal.
- Lifetime: the stream ends on the first of the reply, `AI_STREAM_MAX_SECONDS` (error event
  `stream_timeout`, the turn is cancelled), the client leaving, or an internal failure (`assistant_error`).
  A quiet stream polls for a disconnect every second and sends a heartbeat every
  `AI_STREAM_HEARTBEAT_SECONDS`. `AI_STREAM_PACING_MS` pauses between events (presentation only, 0 to 1000).
  Settings are validated at start-up (heartbeat below lifetime; lifetime at least one provider call).
- Cancellation: whatever ends the stream cancels a turn that is still running and awaits it (shielded, bounded
  by 5 s) before the response closes, so reservations are settled and the request-scoped database session is
  idle when released; no task outlives the request. A provider call already sent is charged its reserved
  estimate (fail closed: `GatekeptLlm` settles on cancellation exactly as on a timeout); a call not yet
  sent is released. A cancelled turn writes no conversation state, while a turn that had finished is stored
  whole even if the client leaves at that moment (the write is shielded).
- Concurrent streams: each open stream holds a request task and, while its turn runs, a database connection,
  so two Redis sorted sets (hashed session and address keys, `stream_slots.py`) cap the open streams (2 per
  session, 4 per address). Every open stream is one member scored by its own expiry (stream lifetime plus the
  5 s cleanup bound plus a 10 s margin); one Lua script drops expired members, checks both caps and adds the
  member to both sets or to neither. The slot is taken before `admit`, so a refused stream (429
  `too_many_streams`, `Retry-After`, no bytes sent) charges no rate limit or budget. Release (idempotent, on
  every path: the `finally` of `stream_turn`, a Starlette background task of the response, a refused admission)
  first cancels the watched turn task if it still runs and waits for it (shielded, bounded by the cleanup
  bound), and only then removes the member; if the turn does not settle in time the slot is kept until it
  expires, so the cap bounds running turns, not only open connections. A slot that is
  never released (process death, a body never iterated) expires at its own deadline; later acquires, refused
  or not, cannot extend it, so a session or address cannot be locked out for good. A Redis outage fails open,
  like the other assistant limits. The database connection goes back to the pool as soon as
  the turn has ended (`session.close`), before the paced tail of events.
- Client fallback: the browser retries on the plain POST only when the request provably never reached the
  assistant: a network error with no response, a 404 (`streaming_disabled` or a missing route), a 405, or a 2xx
  that is not an event stream. A 5xx, a timeout, 429, 422, 403 or any failure after the first event is shown as a
  retryable error, because the backend may already have admitted the request and the POST would be charged to
  the same limits and budgets a second time.
- ADR-0022 section 5 says a disconnect "releases" the provider reservation. The implemented behaviour is
  fail-closed: a provider call already sent is charged its reserved estimate (as on a timeout) and only a call
  not yet sent is released. The ADR wording differs and is flagged for the owner.
- Telemetry: one `ai_turn` per streamed turn through the existing observer, new allow-listed boolean
  `streamed`, and outcome `cancelled` (`error_class` `client_disconnect` or `stream_deadline`) or `error`;
  no content.
- Frontend: `createStreamTransport` (fetch and `ReadableStream`, because `EventSource` cannot send the
  CSRF header; built on `api.open` of the single API client) implements `AssistantTransport`. The status
  line is the only polite live region and changes once per stage; the partial answer is in a region with
  `aria-live="off"`; the finished reply is announced once. Stop aborts through `AbortController`. A stream
  that fails before its first event falls back to the POST; later failures show the retryable error. Payloads
  are validated before rendering (`stream-events.ts`); text is rendered as text.
- Limits: a first token earlier than the whole turn is not offered (validate-then-stream, ADR-0022);
  NFR-PERF-008 (first streamed token with a real provider) is not measurable without one.

### 9.6 Evaluation

- The mock provider makes CI evaluation deterministic; it verifies the
  pipeline (validation, grounding, tool authorization, fallbacks), not
  model quality.
- Real-provider evaluation runs manually and only with approved budgets
  (SHOP-074, excluded until the owner approves paid usage, ADR-0020).

## 10. DevOps Architecture

### 10.1 Progressive Introduction

| Capability | Introduced | Matured | Status |
|---|---|---|---|
| Docker | Basic Dockerfiles, M1 (SHOP-122, implemented) | Production-optimized, digest-pinned, hardened images, M7 (SHOP-075, implemented) | Approved |
| Docker Compose | Backend and frontend, M1 (SHOP-122, implemented); PostgreSQL and a migration step, M2 (SHOP-022, implemented); Redis M3; worker M5 (SHOP-052, implemented) | Modes (dev, test, e2e, perf), the optional `mail` profile and the one-command launch `scripts/up.sh`, M7 (SHOP-076, implemented) | Approved |
| GitHub Actions | Lint, type checks, tests, M1 | E2E, gates, publishing, M7; Terraform checks, M9; promotion, M10 | Approved |
| Automated testing | Unit M1; integration M2; E2E (Playwright and axe-core, `tests/e2e/`) locally and in CI from M3 (SHOP-039, ADR-0013) | E2E in CI, coverage gate, performance baseline, M7 | Approved |
| Security scanning | Gitleaks, Dependabot, pip-audit, npm audit, M1 | Trivy images and IaC, blocking thresholds, SBOM, M7 | Approved |
| Container registry | Local images | GHCR images published on version tags, M7 (ADR-0025, implemented; amd64 only for now); ECR or alternative, M9 | Approved |
| Terraform | Offline `fmt`/`validate`, M9 | Approved foundation, M9; environments, M10 | Approved tool; resources need approval |
| Kubernetes | kind, M8 ([ADR-0027](adr/0027-local-kubernetes-topology.md)) | Cloud only if UD-01 selects Kubernetes | Approved (local) |
| Helm | Charts, M8 (SHOP-086: checked in CI and proven in the local cluster, section 10.5a) | Per-environment values, M10 | Approved |
| Argo CD | kind, M8 (SHOP-087: checked in CI and proven in the local cluster, section 10.5b) | Cloud only if Kubernetes-based | Approved (local) |
| Monitoring and alerts | Health checks, M1; application metrics, M8 (SHOP-088, implemented) | Prometheus, Grafana, Alertmanager, M8 (SHOP-089, implemented; certified in the local cluster on 2026-12-29, [ADR-0028](adr/0028-local-observability-and-watchdog.md)); CloudWatch, M10 | Approved (local) |
| Logging | Structured JSON with correlation IDs, M1 | `kubectl logs` in M8, no aggregation (ADR-0028); CloudWatch Logs, M10 | Approved |
| Tracing | Application spans over OTLP, M8, off by default (SHOP-088, implemented) | Collector and Jaeger, M8 (ADR-0028) | Approved (local) |
| Rollback | Revert-based, M7 | Argo CD rollback by a revert, M8 (SHOP-091: rehearsed, 575 s for a tag alone, [GITOPS](GITOPS.md) section 5); cloud runbooks, M10 | Approved (local) |

### 10.2 Environments

| Environment | Purpose | Platform | Status |
|---|---|---|---|
| Development | Daily work, demo data, mock AI | Local machine: native processes or Docker Compose | Approved |
| CI | Automated validation | GitHub-hosted runners with service containers | Approved |
| Local Kubernetes | Helm, GitOps and observability practice | kind | Approved (M8) |
| Staging | Pre-production verification, ephemeral | AWS per UD-01 | Deferred, approval required |
| Production (demo) | Public portfolio demo during demo windows | AWS per UD-01 | Deferred, approval required |

### 10.3 Immutable Image Promotion

1. CI builds each image **once** from `main` and tags it with the commit
   SHA (plus a version tag for releases).
2. The image is scanned and pushed to the registry; deployments reference
   it by **digest**.
3. Staging deploys the digest; after verification, production values are
   updated to the **same digest** through a reviewed change.
4. Environment differences come only from configuration and secrets.
   Images are never rebuilt per environment.
5. Rollback re-deploys the previous digest (Git revert in GitOps).

### 10.4 Container Images (SHOP-075)

| Image | Build | Runtime base | Commands |
|---|---|---|---|
| `eshop-ai-backend` | `uv sync --locked --no-dev`, bytecode compiled in the builder stage | `python:3.13.18-slim-trixie` pinned by digest, no pip | API `python -m app`, migration `alembic upgrade head`, worker `python -m app.worker` (one image, three commands) |
| `eshop-ai-frontend` | `npm ci`, `next build` (`output: "standalone"`) | `node:26.13.1-alpine` pinned by digest, no npm | `node server.js` with three preloads from `./server/`: `json-logs.cjs`, `trusted-proxy.cjs`, `drain.cjs` |

All three application containers run non-root with a read-only root file system, `/tmp`
(and for the frontend `/app/.next/cache`) as tmpfs, all capabilities dropped and
`no-new-privileges`; they receive configuration only through environment variables at run
time. Base images are multi-arch (`linux/arm64`, `linux/amd64`) and pinned by index digest,
so the same Dockerfile gives the same base on a Mac and on CI. A separate worker image is
not justified: it would duplicate the dependency layer and add a second artifact to scan,
sign and promote (section 10.3). Evidence: `docs/evaluations/images-2026-12.md`.

### 10.5 Local Compose Modes (SHOP-076)

One `compose.yaml` (hardened images, section 10.4) plus overlays; `scripts/up.sh` selects the combination and
generates the git-ignored env file with throwaway secrets when none exists.

| Mode | Overlay | Purpose |
|---|---|---|
| `local` | none | Production-like local operation: PostgreSQL, Redis, `migrate` (one-shot, migration role), backend, worker, frontend, local media volume, optional Mailpit |
| `dev` | none, infrastructure services only | Native backend and frontend against containerized PostgreSQL, Redis, Mailpit |
| `test` | `deployment/compose/compose.test.yaml` | Integration tests: disposable PostgreSQL (tmpfs) and Redis, no applications |
| `e2e` | `tests/e2e/compose.e2e.yaml` | The CI end-to-end stack (and its `degraded` profile) |
| `perf` | `deployment/compose/compose.perf.yaml` | PE-1 (PRD 14.1): CPU and memory limits per container, own project and volume, `eshop_perf` database |

Nothing here reaches a cloud account; the same images are the ones Kubernetes (M8) and the cloud (M9/M10) will
promote by digest (section 10.3).

### 10.5a Helm Charts (SHOP-086)

**Status:** checked in CI (`scripts/check_charts.sh`) and run in the local cluster on 2026-12-28 and 29 with `scripts/cluster.sh proofs`
([results](evaluations/cluster-batch-b-2026-12.md)). Use: `docs/DEVELOPMENT.md` section 7.4.

| Chart | Content |
|---|---|
| `eshop-data` | PostgreSQL (StatefulSet, volume), Redis, Mailpit, and both directions of every network rule that leads to them and to the DNS |
| `eshop-app` | Migration Job, backend, worker, frontend, settings, the product image volume, and the rules visitor to frontend and frontend to backend |

- **Order:** the migration is a Helm hook before install and upgrade, which Argo CD runs before each sync. At that moment
  the rest of `eshop-app` does not exist, so its network rule is part of `eshop-data` and its settings are in the Job.
- **Network rules** are a list of connections in one template per chart. Each chart closes the namespace by itself, so
  `eshop-app` without `eshop-data` can reach nothing.
- **Settings** are part of the pod, not of a ConfigMap, so old and new pods never share them, also after a failed
  update and under Argo CD. A change replaces the pods.
  Secrets are created outside the charts (`docs/SECURITY.md` section 16).
- **Probes:** the worker's liveness check asks only whether both of its loops go round. A database outage makes the
  worker unready but doesn't restart it. The backend must reach the database once to start (up to 10 minutes), so an
  update with wrong settings never replaces the old pod. After that it stays in its Service during an outage and
  answers 503 at once; without any pod in the Service, visitors would wait 10 s for a 502. So Kubernetes shows the backend
  as ready then: monitoring must ask `/health/ready` itself.
- **Product images:** one volume, written by the worker and mounted read-only in the backend. This works on one node;
  several nodes need shared or object storage first.
- **Database connections:** at most 11 per API process (10, and 1 for its readiness check), 10 per worker and 1 per
  migration run, 2 for the Watchdog. The most at one time is 35: 22 for the backend during an update, 10 for the worker, 2 for the
  Watchdog, 1 for the migration (limit 80 of 100).
- **Memory:** requests 928 MiB and limits 2,720 MiB for the running pods, the Watchdog included. The migration adds a limit of 384 MiB before
  an update, and a second backend and frontend pod add 1,280 MiB during it.
- **Shared files:** `deployment/helm/shared/` and the database start scripts are used through symbolic links, so there
  is one copy of each. All links stay inside the repository.

### 10.5b GitOps with Argo CD (SHOP-087)

**Status:** run in the local kind cluster on 2026-12-27, and checked in CI without a cluster (`scripts/check_argocd.sh`, in
the job `Cluster manifests (Argo CD and admission)`). Use: [GITOPS.md](GITOPS.md).

| Part | Decision and reason |
|---|---|
| Installation | The official manifest of v3.6.7, pinned by commit and checksum, changed with kustomize (`deployment/argocd/install/`). No single sign-on, notifications or ApplicationSet controller |
| Parts that run | Controller, repo server and Redis. The web server has 0 replicas and runs only during `argocd ui`: deploying does not need it |
| Redis | The image that the application uses, not the one of upstream: one image fewer to load, scan and update |
| Memory | Requests 240 MiB, limits 832 MiB; the web page adds 64 and 192 MiB while it is open. Measured on 2026-12-27, highest value: controller 179 MiB (limit 384), repo server 178 (384), Redis 48 (64), web server 39 (192), test Git server 97 (128). No restart. The repo server is often above its request of 96 MiB |
| Applications | `eshop-data` and `eshop-app`, both from `main` of the public repository, read without credentials |
| No parent Application | The script applies the project and both Applications. A merged commit can change what runs, but not what Argo CD is allowed to do, and the script can wait for the database before it creates `eshop-app` |
| Order later on | Both Applications follow the same commit at the same time. The migration waits for PostgreSQL itself, and a failed sync is repeated twice |
| Automatic sync | On for both, with repair of manual changes. A repair touches only the changed objects and does not run the migration |
| Failed update | No automatic return to the old version. If the migration succeeded but the new pods don't start, backend and frontend stay on the old version and the worker is down until the revert is merged. Argo CD does not repeat anything, because the cluster already matches Git ([GITOPS.md](GITOPS.md) section 4) |
| Removing (prune) | On for `eshop-app`, off for `eshop-data`. The database's StatefulSet and the product image volume are also protected by an annotation and by missing rights |
| Rights | Exactly listed and compared in CI, only in the namespaces `eshop` and `argocd`; the owner accepted the rights on NetworkPolicies and Services for the local cluster on 2026-12-27, and on 2026-12-28 for the three metrics Services ([SECURITY.md](SECURITY.md) section 16.1) |
| Rules of the API server | In `eshop` it refuses every Service, address list and NetworkPolicy that is not approved, for everybody (`deployment/kubernetes/admission.yaml`). Built into Kubernetes; the script applies them, and Argo CD has no right on them |
| Image tag | One line in `deployment/helm/eshop-app/values-image.yaml`, written by `argocd promote` after the images are in the cluster |
| Tests before a merge | The same files with another source: a pushed branch, or a commit of this computer through a small read-only Git server in the cluster |

### 10.5c Monitoring (SHOP-089)

**Status:** checked in CI (`scripts/check_monitoring.sh`, job `Cluster manifests (Monitoring)`) and run in kind. On 2026-12-29 every cause passed
there in one run (73 of 73 checks). Use, memory, connections and proofs: [MONITORING.md](MONITORING.md).

| Part | Decision and reason |
|---|---|
| Installation | Plain manifests and settings in `monitoring/`, applied by `scripts/cluster.sh monitoring up`. Not by Argo CD: it would need rights in more namespaces |
| Targets | Fixed Services for metrics only (`backend-metrics`, `worker-metrics`, `watchdog-metrics`), so Prometheus needs no right in Kubernetes and the public Service of the backend does not offer the metrics port |
| kube-state-metrics | Two Roles instead of a ClusterRole: list and watch pods, Deployments and StatefulSets in `eshop` and `monitoring`. Ten metrics are exported |
| Alerts | 18 names, tested with promtool. A cause silences only its own effects in Alertmanager (table: `tests/monitoring/silence.py`). Missing numbers are an alert of their own; one alert always fires |
| Contract | A test reads `catalog.py` and refuses alerts and dashboards with an unknown metric, label or value |
| Grafana | Only the data source for Prometheus starts. The other 15 of its image were a process each and used up its memory limit (then 320 MiB, now 384); a test compares the list with the image |
| Traces | Collector and Jaeger in a separate folder, off by default. The Collector keeps only the attributes of section 5.2 |
| Watchdog | Its pod, Secret and network rules are in the chart `eshop-app`; the process is in section 5.3. It asks the API on `backend-metrics:9464`; port 8000 accepts the frontend only |

### 10.6 CI/CD Pipeline (SHOP-080)

Diagram: [CICD_PIPELINE.md](CICD_PIPELINE.md). Decision: [ADR-0025](adr/0025-container-registry-and-image-publishing.md).

| Stage | Workflow | Behaviour |
|---|---|---|
| Change detection | `ci.yml` `changes` | Path filter on pull requests; push, manual and scheduled runs run every job |
| Verify | `ci.yml` | Lint, types and import contracts; four backend shards with PostgreSQL and Redis; combined coverage with an 80% gate per critical module (`scripts/coverage_gate.py`); AI evaluation; frontend; API drift; end-to-end split over four jobs; repository checks; charts, Argo CD and monitoring in three parallel jobs (always, sections 10.5a to 10.5c) |
| Gate | `CI result`, `Security result`, `Gitleaks` | Required checks; both aggregators fail closed (only success, or a PR skip proven unnecessary) |
| Scan | `security.yml`, `image-security.yml` | Secrets, dependencies, Trivy config and images (CRITICAL, fixable HIGH), CycloneDX SBOM |
| Build once | `image-security.yml` | One build per image and architecture, layer cache in the GitHub Actions cache, archive exported |
| Publish | `images.yml` | Version tags and manual runs only; the scanned archive is pushed to GHCR as `sha-<commit>-<arch>`, then `sha-<commit>` and `<version>` tags that are never overwritten (an image index whose entries are exactly the scanned per-architecture digests: one entry while only amd64 is published, see `PUBLISH_PLATFORMS`) |
| Release assets | `images.yml` | SBOMs attached to the release of the tag when it exists |

Deployments (M8) pin the digest or the commit tag (section 10.3). Open points: the end-to-end suite builds
its own images from the same Dockerfiles and layer cache instead of testing the exported archive, so the
tested and the published image share layers but not an image ID; signing and a manual approval environment
for publishing are not in place.

### 10.7 Performance Testing (SHOP-081, ADR-0024)

The baseline measures the PRD 14.1 reference environment PE-1 locally: the full Compose stack
(production images, `APP_DEBUG=false`, `INFO` logging) with the container limits backend 2 vCPU /
2 GB, worker 1 vCPU / 1 GB, PostgreSQL 2 vCPU / 2 GB, Redis 0.5 vCPU / 512 MB and frontend
1 vCPU / 1 GB, on the isolated `eshop_perf` database (10,000 products, 500 customers, 5,000
orders from seed 20261201). The load generator runs outside the limits.

| Concern | Tool and method | Where |
|---|---|---|
| API load (NFR-PERF-001 to 004) | k6 (digest-pinned image): 20 signed-in virtual users, seeded weighted journey, 1 to 3 s think time, 2 min warm-up, 1 min ramp-up, 10 min steady state, 30 s ramp-down, median of three runs | `tests/performance/k6/api-load.js` |
| Assistant (NFR-PERF-007) | k6, 5 virtual users for 5 minutes, mock provider, the AI evaluation queries | `tests/performance/k6/assistant.js` |
| Checkout concurrency (NFR-REL-001) | k6: 50 simultaneous purchases of a 10-unit product, then verified in the database | `k6/checkout-concurrency.js`, `tools/verify_checkout.py` |
| Import throughput (AC-026, NFR-PERF-009) | 10,000-row CSV through the admin API, one worker | `tools/import_run.py` |
| Core Web Vitals and scores (NFR-PERF-005, 006) | Lighthouse CLI, mobile profile; INP with Playwright and `web-vitals` on scripted interactions (Lighthouse cannot measure INP) | `lighthouse/`, `inp/` |

Every run records the hardware, the limits Docker applied, the commit, the dataset seed and the
background load of the machine (a run on a busy machine is refused or flagged). Requests go
directly to the backend, so the per-IP rate limits of the load generator's single address are
raised in the perf overlay `tests/performance/compose.perf.yaml`; the limiter still runs on every
request. A manual workflow (`.github/workflows/perf.yml`) runs a short smoke only. Results:
`docs/evaluations/performance-baseline-2026-12.md`. The PE-1 figures are an indicative baseline of
one developer machine, not a capacity guarantee; SHOP-112 repeats the test at scale.

## 11. AWS Architecture

Status: **Deferred.** No AWS architecture is selected; nothing is
provisioned without an approved cost estimate
([ADR-0006](adr/0006-local-first-incremental-cloud.md), CLAUDE.md section 12). The decision is made in
SHOP-093 (UD-01, UD-02, UD-05, UD-09).

### 11.1 Deployment Alternatives

| Option | Description | Strengths | Weaknesses | Indicative fixed cost (provisional) |
|---|---|---|---|---|
| A. EC2-based | One small instance running the containers (Docker Compose or single-node k3s) | Lowest cost and complexity; easy teardown | Single point of failure; manual patching; less "managed" experience | One small instance plus storage; no control-plane or NAT charge if designed carefully |
| B. ECS | Managed container orchestration (Fargate or EC2 capacity) | Managed scheduling, IAM per task, good AWS learning value | Load balancer and networking costs; no Argo CD | Fargate per vCPU-hour and GB-hour; load balancer hourly charge |
| C. EKS | Managed Kubernetes | Reuses Helm and Argo CD; strongest Kubernetes showcase | Highest cost and complexity | Control plane ≈ $0.10/hour (≈ $73/month) plus nodes and networking |
| D. Hybrid | Kubernetes, Helm and Argo CD demonstrated on local kind; AWS runs option A or B | Shows both skill sets at low cost | GitOps shown locally only | As option A or B |

All prices are **provisional and unverified**, given for us-east-1 at the
time of writing. They must be verified with the AWS Pricing Calculator in
SHOP-093. Other fixed costs to evaluate include NAT gateways
(≈ $0.045/hour plus data processing), public IPv4 addresses
(≈ $0.005/hour each) and Secrets Manager (≈ $0.40 per secret per month).

### 11.2 Service Applicability

| Service | Potential use | Classification |
|---|---|---|
| IAM | Least-privilege roles, GitHub OIDC | Required for any AWS deployment |
| VPC | Network isolation and security groups | Required (default or custom VPC) |
| Compute (EC2, ECS or EKS) | Run containers | Required; option per UD-01 |
| ECR | Image registry | Optional (an approved free registry may suffice) |
| CloudWatch | Logs, metrics, alarms | Required at a basic level; retention limited for cost |
| RDS for PostgreSQL | Managed database with backups | Optional; alternative is PostgreSQL in a container with scheduled backups |
| S3 | Product images, Terraform state, backups | Optional; likely for Terraform state |
| CloudFront | CDN and TLS for the frontend | Optional; depends on UD-02 |
| Secrets Manager or SSM Parameter Store | Managed secrets | Required in some form; service chosen by cost |
| ElastiCache | Managed Redis | Optional; Redis may run in a container |

## 12. Security and Reliability

The complete threat model is maintained in [SECURITY.md](SECURITY.md)
(SHOP-004). This section records the architectural controls.

### 12.1 Trust Boundaries

| ID | Boundary | Main controls |
|---|---|---|
| TB-1 | Internet ↔ frontend | TLS (cloud), security headers, CSP, rate limits |
| TB-2 | Frontend ↔ backend API | Session cookie, CSRF, server-side authorization, validation |
| TB-3 | Backend ↔ data stores | Private network, least-privilege database roles, credentials from secrets |
| TB-4 | Backend ↔ external providers | Integration layer, Gatekeeper, timeouts, response validation, SSRF protection |
| TB-5 | Backend ↔ LLM | No personal data in prompts; model output treated as untrusted |
| TB-6 | CI/CD ↔ cloud | OIDC, scoped roles, manual approval gates |
| TB-7 | Operator ↔ DevOps AI | Role restriction, read-only tools, human approval for actions |

### 12.2 Threat Model Summary (STRIDE)

| Threat | Example | Mitigation |
|---|---|---|
| Spoofing | Session theft or credential stuffing | `HttpOnly` cookies, session rotation, rate limits, Argon2id |
| Tampering | Client-side price manipulation | Server-side totals; client prices ignored (FR-CART-004) |
| Repudiation | Disputed admin change | Append-only audit events with correlation IDs |
| Information disclosure | Stock counts, account enumeration, error details | Availability categories, uniform auth errors, problem details without internals |
| Denial of service | Search or assistant abuse | Gatekeeper limits, pagination caps, AI budgets |
| Elevation of privilege | Customer calling admin APIs; prompt injection triggering tools | RBAC and object-level checks; read-only, authorized tools |

### 12.3 Controls

| Area | Control |
|---|---|
| Authentication and authorization | Cookie sessions with CSRF protection; RBAC with object-level checks ([ADR-0004](adr/0004-cookie-sessions-and-csrf.md)) |
| Least privilege | Separate database roles for application and migrations; scoped provider credentials; scoped IAM roles |
| Secrets | `.env` locally (git-ignored); managed secrets in the cloud; never in images, logs or prompts |
| Network isolation | Local ports bound to `127.0.0.1`; in the cloud, data stores not publicly reachable |
| Dependency security | Lockfiles; Dependabot, pip-audit, npm audit (M1); Trivy and SBOM (M7) |
| Health and readiness | Liveness reports process health; readiness checks critical dependencies (database, Redis) via Watchdog checks |
| Auditability | Audit events for back-office writes, security events and AI approvals |

### 12.4 Backup and Recovery

| Environment | Strategy |
|---|---|
| Local | Demo data is reproducible from seeders; optional `pg_dump` script |
| Cloud | Managed snapshots (if RDS) or scheduled `pg_dump` to storage; restore tested (NFR-REL-006: RPO ≤ 24 h, RTO ≤ 4 h) |

### 12.5 Failure Handling

| Failure | Behaviour |
|---|---|
| PostgreSQL unavailable | Readiness fails (within about 1 s, also when the server accepts connections but never answers); API returns a 503 problem with `Retry-After`; no partial writes |
| PostgreSQL silent (accepts, never answers: a paused server, a dead network path) | `database/silence.py`, API only. No wait for an answer or a free connection lasts longer than `DATABASE_STATEMENT_TIMEOUT_MS` plus 1 s (6 s by default), a new connection attempt no longer than `DATABASE_CONNECT_TIMEOUT_SECONDS` (5 s). The request then gets the 503, before the frontend proxy gives up at 10 s; this holds for a warm pool, a cold pool and a server that goes silent during a request, as long as the work before took less than about 4 s. Afterwards the old pool is replaced and new connections are refused at once; every 2 s one request tries again, so recovery needs no restart. **Writes:** without a COMMIT nothing was saved. If the answer to COMMIT is lost, the change may have been saved: the 503 says so, and only the `Idempotency-Key` of an order makes repeating it safe (the repeat returns the stored order). Seeders, commands, migrations and worker jobs have no such limit, because one of their waits can cover many statements (the worker limits only its own short calls, section 3.6) |
| Redis unavailable | Readiness stays up (Redis is a non-critical check, logged); public catalog reads continue; the assistant answers 503 with `Retry-After` like every unsafe request (no keyword fallback, since the session comes first); sign-in and registration rate limiting fails closed (503), catalog rate limiting fails open with an alert; session-dependent requests return 503 with `Retry-After` (sessions are in Redis, ADR-0012) |
| Redis hanging (accepts, never answers) | Readiness stays up and answers within about 1 s. Every client (`database/redis.py`) has one retry after 0.25 s and a `REDIS_TIMEOUT_SECONDS` (2 s) limit per attempt, so a call fails after about 4.3 s (6.3 s if new connections are not accepted either, or Redis stops for good inside a watched transaction) and the rows above apply below the frontend's 10 s limit: search and media answer 200, sign-in, registration, cart and checkout answer 503 with `Retry-After`. Best-effort calls after that do not add up: the sign-in rate limit refund and the session check under the guest cart lock each get 2 s in all. **Exception:** if Redis answers only some commands (an intermittent fault), storing the session at sign-in starts again after each lost watch, up to 16 times (`modules/auth/session_cap.py`), so a sign-in can take about 32 s in the backend and the frontend gives up at 10 s; no session is issued without a completed write. The background job that revokes sessions has no limit on such restarts. If Redis stops in the middle of an assistant message, the calls of that turn add up: up to about 13 s, or 17 s for a streamed answer. A dropped connection or one lost reply is survived; a longer refusal of connections now fails instead of being waited out |
| LLM provider unavailable or budget exhausted | Assistant returns a fallback message; keyword search remains available |
| Redis partially failing (assistant) | Assistant message limits and stream slots fail open to the keyword fallback (no LLM call, at most one catalog search), bounded per process (`AI_DEGRADED_*`: excess gets a fast 503 `assistant_busy`); the Gatekeeper fails closed, so no provider spend is possible |
| External data source failing | Bounded retries, then dead-letter; circuit breaker (ADV); catalog unaffected |
| Worker down | Jobs remain queued; the Watchdog reports the missing beat after 90 s and three rounds, then the waiting queue |
| API, worker, PostgreSQL or Redis down, silent or slow | The Watchdog goes on and reports it (section 5.3). What it cannot read is `unknown` and absent, never healthy |
| Watchdog down or stuck | The shop is not affected. `eshop_watchdog_last_round_timestamp_seconds` stops or is absent; liveness fails after 48 s and the orchestrator restarts it |
| Unexpected exception | Generic 500 problem with correlation ID; details only in logs |

## 13. Architecture Evolution

| Stage | Description | Milestones |
|---|---|---|
| E0 | Modular monolith running locally (natively or in basic containers) | M1–M4 |
| E1 | Same codebase as two processes: API and worker | M5 |
| E2 | Production-optimized containers and mature CI/CD | M7 |
| E3 | Kubernetes deployment through Helm and Argo CD on kind | M8 |
| E4 | Cost-approved cloud deployment of the same images | M9–M10 |

Running the worker as a separate process (E1) is **process separation**,
not a microservice: it shares the codebase, database and release cycle.

**Conditions that may justify extracting a service** (any one, sustained
and measured, plus an ADR):

| Candidate | Condition |
|---|---|
| Independent worker service | Worker releases need a different cadence from the API in at least 3 consecutive releases, or worker resource needs require scaling independently by at least 2× the API replicas |
| AI service (`services/ai/`) | AI requests cause API p95 latency to exceed NFR-PERF targets in two consecutive load tests despite worker offloading and limits; or AI needs a different runtime or dependency set that conflicts with the backend; or a security boundary requires separate credentials |
| Shared integration package | Two or more independently deployed services need the same integrations |

Until these conditions are met, new capabilities are added as modules or
platform components inside the monolith.
