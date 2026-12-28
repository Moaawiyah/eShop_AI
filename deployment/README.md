# deployment/

Container and orchestration assets. Local-first: nothing here deploys to a cloud account.

| Path | Content | Status |
|---|---|---|
| `docker/postgres/` | Role and database initialization used by Compose and CI (SHOP-022) | Implemented |
| `docker/redis/` | Redis start script that writes the ACL file to tmpfs (SHOP-030) | Implemented |
| `compose/` | Compose overlays: `compose.test.yaml` (disposable PostgreSQL and Redis for integration tests), `compose.perf.yaml` (PE-1 limits, isolated perf database and volume); used through `scripts/up.sh` (SHOP-076) | Implemented |
| `kubernetes/` | `versions.env` (pinned tools and images), `kind-cluster.yaml`, `namespace.yaml` (the application's namespace), and `proofs/`: the throwaway namespaces in which the charts are proven. Used through `scripts/cluster.sh` (SHOP-085, `docs/DEVELOPMENT.md` section 7.4) | Implemented |
| `argocd/` | Argo CD: the changes to the official manifest (`install/`), the projects, both Applications (`apps/`) and a Git server for tests (`local-source.yaml`). Used through `scripts/cluster.sh argocd` (`docs/GITOPS.md`). Check with `scripts/check_argocd.sh` | Implemented; checked in CI and proven in the local cluster (M8, SHOP-087) |
| `helm/` | Charts `eshop-data` (PostgreSQL, Redis, Mailpit) and `eshop-app` (migration, backend, worker, frontend), and `shared/` with the templates both use through symbolic links. Check with `scripts/check_charts.sh` | Implemented; checked in CI and proven in the local cluster (M8, SHOP-086) |

The Dockerfiles live next to the applications (`backend/Dockerfile`, `frontend/Dockerfile`)
because the build context is the application directory; `compose.yaml` is at the repository root.

## Images (SHOP-075)

- `eshop-ai-backend`: one image for the API, the migration job and the worker (only the
  command differs). `eshop-ai-frontend`: Next.js standalone server.
- Bases are pinned by tag and index digest and are multi-arch (`linux/arm64`, `linux/amd64`).
  Update a pin with `docker buildx imagetools inspect <image>:<tag>`, then change tag and
  digest together.
- Runtime images contain no package manager, compiler, tests or dev dependencies, run as a
  non-root user, and expect a read-only root file system with tmpfs for `/tmp` (and
  `/app/.next/cache` for the frontend).
- Configuration and secrets are injected at run time as environment variables; none is part of
  a layer. Do not add `ENV`/`ARG` secrets to a Dockerfile.
- Build: `IMAGE_TAG=dev docker compose build` (default tag `local`).
- Evidence and measurements: `docs/evaluations/images-2026-12.md`. Details: `docs/DEVELOPMENT.md`
  section 7.2 and `docs/ARCHITECTURE.md` section 10.4.

Rollback of an image change: revert the commit; images are rebuilt from the previous
Dockerfile and lockfiles (no state is stored in an image).

## Local Compose modes (SHOP-076)

`scripts/up.sh [local|dev|test|e2e|perf|down]` is the one-command entry point (details: `docs/DEVELOPMENT.md`
section 7.3). Overlays here are applied on top of the root `compose.yaml`; their paths are relative to the
repository root. Rollback: `scripts/up.sh down` (data kept) or `down --purge` (data deleted after confirmation).
