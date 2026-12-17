# deployment/

Container and orchestration assets. Local-first: nothing here deploys to a cloud account.

| Path | Content | Status |
|---|---|---|
| `docker/postgres/` | Role and database initialization used by Compose and CI (SHOP-022) | Implemented |
| `docker/redis/` | Redis start script that writes the ACL file to tmpfs (SHOP-030) | Implemented |
| `kubernetes/`, `helm/` | kind manifests and Helm charts | Planned (M8) |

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
