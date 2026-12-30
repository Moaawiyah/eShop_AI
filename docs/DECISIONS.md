# eShop_AI — Architecture Decision Index

Architecture Decision Records (ADRs) live in [`docs/adr/`](adr/). Use the
[template](adr/template.md) for new decisions.

## Accepted and Proposed ADRs

| Number | Title | Status | Date |
|---|---|---|---|
| [ADR-0001](adr/0001-monorepo-and-modular-monolith.md) | Monorepo and modular monolith | Accepted | 2026-11-25 |
| [ADR-0002](adr/0002-ai-inside-backend.md) | AI inside the backend initially | Accepted | 2026-11-25 |
| [ADR-0003](adr/0003-internal-sdk-and-provider-abstraction.md) | Internal SDK and provider abstraction | Accepted | 2026-11-25 |
| [ADR-0004](adr/0004-cookie-sessions-and-csrf.md) | Cookie-based sessions with CSRF protection | Accepted | 2026-11-25 |
| [ADR-0005](adr/0005-integer-cents-usd.md) | Money as integer cents in USD | Accepted | 2026-11-25 |
| [ADR-0006](adr/0006-local-first-incremental-cloud.md) | Local-first development and incremental cloud adoption | Accepted | 2026-11-25 |
| [ADR-0007](adr/0007-postgresql-primary-database.md) | PostgreSQL as the primary database | Accepted | 2026-11-25 |
| [ADR-0008](adr/0008-docker-and-kubernetes-adoption.md) | Docker and Kubernetes adoption strategy | Accepted | 2026-11-25 |
| [ADR-0009](adr/0009-typed-settings-feature-flags.md) | Typed settings for feature flags | Accepted | 2026-11-28 |
| [ADR-0010](adr/0010-openapi-typescript-client.md) | OpenAPI type generation with a thin hand-written client | Accepted | 2026-11-28 |
| [ADR-0011](adr/0011-postgresql-search-and-data-access.md) | PostgreSQL-native search and data access conventions | Accepted | 2026-12-01 |
| [ADR-0012](adr/0012-redis-session-store.md) | Redis session store and rate-limit counters | Accepted | 2026-12-05 |
| [ADR-0013](adr/0013-playwright-end-to-end-tests.md) | Playwright and axe-core for end-to-end and accessibility tests | Accepted | 2026-12-05 |
| [ADR-0014](adr/0014-redis-rate-limiter.md) | Redis rate limiter for inbound limits | Accepted | 2026-12-05 |
| [ADR-0015](adr/0015-admin-charting-library.md) | Recharts for admin dashboard charts | Accepted | 2026-12-11 |
| [ADR-0016](adr/0016-postgresql-job-runner-and-scheduler.md) | PostgreSQL-backed job runner and scheduler | Accepted | 2026-12-16 |
| [ADR-0017](adr/0017-product-data-sources.md) | Product data sources for import and synchronization | Accepted | 2026-12-16 |
| [ADR-0018](adr/0018-product-image-storage.md) | Product image storage and safe image ingestion | Accepted | 2026-12-16 |
| [ADR-0019](adr/0019-local-mail-catcher.md) | Local mail catcher (Mailpit) | Accepted | 2026-12-16 |
| [ADR-0020](adr/0020-llm-provider-strategy-and-token-budget.md) | LLM provider strategy, SDK choice and token budget (UD-06) | Accepted (deciders: Project owner; confirmed 2026-12-17 at M6 acceptance; amendments accepted 2026-12-17, subject to the M7 Batch A hardening) | 2026-12-16 |
| [ADR-0021](adr/0021-mcp-transport-and-exposure.md) | MCP transport and exposure (UD-10) | Accepted (deciders: Project owner; confirmed 2026-12-17 at M6 acceptance) | 2026-12-16 |
| [ADR-0022](adr/0022-ai-assistant-runtime-safety.md) | AI assistant runtime: conversation state, privacy, prompt-injection defences and streaming | Accepted (deciders: Project owner; confirmed 2026-12-17 at M6 acceptance; amendments accepted 2026-12-17, subject to the M7 Batch A hardening) | 2026-12-16 |
| [ADR-0023](adr/0023-semantic-retrieval-for-the-shopping-assistant.md) | Semantic retrieval for the shopping assistant (SHOP-072): defer, evidence recorded | Accepted (decision: defer; deciders: Project owner, 2026-12-17) | 2026-12-17 |
| [ADR-0024](adr/0024-load-testing-and-web-vitals-tooling.md) | Load-testing and Web Vitals tooling (UD-12): k6 pinned by digest, Lighthouse, Playwright with web-vitals for INP | Accepted (deciders: Project owner, M7 direction: prefer k6; 2026-12-17) | 2026-12-17 |
| [ADR-0025](adr/0025-container-registry-and-image-publishing.md) | Container registry (GHCR) and image publishing on version tags | Accepted (deciders: Project owner, M7 direction: prefer GHCR if free; 2026-12-18) | 2026-12-17 |
| [ADR-0026](adr/0026-astryx-storefront-design-components.md) | Astryx components for the storefront design | Accepted (deciders: Project owner, 2026-12-19) | 2026-12-19 |
| [ADR-0027](adr/0027-local-kubernetes-topology.md) | Local Kubernetes topology: one kind node, local ARM64 images, localhost access, default-deny policies, Helm and Argo CD | Accepted (deciders: Project owner, 2026-12-19); amended 2026-12-27 and 2026-12-28; implemented, M8 accepted 2026-12-30 | 2026-12-19 |
| [ADR-0028](adr/0028-local-observability-and-watchdog.md) | Local observability (Prometheus, Grafana, Alertmanager, OpenTelemetry, Jaeger) and Watchdog | Accepted (deciders: Project owner, 2026-12-19); amended 2026-12-27; implemented, M8 accepted 2026-12-30 | 2026-12-19 |
| [ADR-0029](adr/0029-realworld-catalog-profile.md) | Isolated `synthetic` and `realworld` catalog profiles (M5 import reuse, no ratings on real products, labelled simulated commerce) | Accepted (deciders: Project owner, 2026-12-22) | 2026-12-22 |

The project owner accepted ADR-0016 to ADR-0019 with the conditional M5
acceptance on 2026-12-16.

## Pending Decisions

Unresolved decisions are tracked in PRD section 20.3 and become ADRs when
they are made. Decided: UD-03 (ADR-0017), UD-04 (ADR-0016), UD-06 (ADR-0020),
UD-07 (ADR-0011), UD-08 (ADR-0012), UD-10 (ADR-0021), UD-11 (repository is
public: owner decision, verified 2026-11-25, SHOP-006 and SHOP-008), UD-12
(ADR-0013, ADR-0024), UD-13 (ADR-0009), UD-14 (ADR-0010) and UD-15 (ADR-0019).
Still open:

| PRD ID | Decision | Decided in |
|---|---|---|
| UD-01 | AWS container platform | SHOP-093 |
| UD-02 | Frontend hosting model | SHOP-093 |
| UD-05 | Monthly AWS budget ceiling | Before cloud deployment |
| UD-09 | Cloud object storage for images (local storage decided in ADR-0018) | SHOP-093 |

## Process

1. Copy `adr/template.md` to `adr/NNNN-short-title.md` using the next free
   number.
2. Set the status to *Proposed* and add a row to the table above.
3. Major architectural changes require project owner approval
   (CLAUDE.md section 12) before the status becomes *Accepted*.
4. Accepted ADRs are not edited in substance; a new ADR supersedes them
   and both rows are updated.
