# eShop_AI backend image (SHOP-122 basic, SHOP-075 production). Build context: backend/.
# One image serves the API (`python -m app`), the migrations (`alembic upgrade head`) and the
# background worker (`python -m app.worker`); Compose and Kubernetes only change the command.
#
# Target architecture: linux/arm64 (Apple Silicon, local) and linux/amd64 (CI, cloud); both
# bases below are multi-arch indexes, so the digests pin every platform at once.
# Bases are pinned by tag AND digest (Dependabot updates both together).

FROM python:3.13.18-slim-trixie@sha256:608ead88b4be5e5f73e861b3fc7cc07076c9565a907051140a252e4d7be36534 AS deps
# Bytecode is compiled at build time so the read-only runtime never writes .pyc files.
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_NO_PROGRESS=1
# uv from its official image; dependencies come only from uv.lock (`--locked`).
COPY --from=ghcr.io/astral-sh/uv:0.11.10@sha256:bca7f6959666f3524e0c42129f9d8bbcfb0c180d847f5187846b98ff06125ead /uv /usr/local/bin/uv
WORKDIR /app
# Dependency layer: rebuilt only when pyproject.toml or uv.lock change; the wheel cache is a
# BuildKit cache mount (never part of an image layer).
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-install-project \
    && find /app/.venv -type d \( -name tests -o -name test \) -prune -exec rm -rf {} +

# Application stage: a source change rebuilds only this stage; the venv layer copied from
# `deps` stays cached.
FROM deps AS builder
COPY app ./app
COPY alembic.ini ./
COPY migrations ./migrations
# Application bytecode with hash-based invalidation (no mtime dependence: valid on a read-only
# file system, same output for the same source).
RUN /app/.venv/bin/python -m compileall -q -j 0 --invalidation-mode unchecked-hash app migrations

FROM python:3.13.18-slim-trixie@sha256:608ead88b4be5e5f73e861b3fc7cc07076c9565a907051140a252e4d7be36534 AS base
# No package manager in the runtime image: pip is removed (psycopg[binary] and every other
# dependency ship as wheels, so nothing is compiled or installed at run time). The app user
# and the media root are created here too. Security updates of the Debian packages published
# since the pinned digest are applied at build time (the digest pins the starting point; the
# lists are removed again, so no apt cache stays in the image).
RUN set -eux; \
    apt-get update; \
    apt-get upgrade -y --no-install-recommends; \
    rm -rf /var/lib/apt/lists/*; \
    python -m pip uninstall -y pip; \
    if python -c "import pip" 2>/dev/null; then echo "pip is still installed" >&2; exit 1; fi; \
    groupadd --system --gid 10001 app; \
    useradd --system --uid 10001 --gid app --no-create-home --shell /usr/sbin/nologin app; \
    mkdir -p /var/media; \
    chown 10001:10001 /var/media

# Flattened runtime: the cleaned file system is copied into an empty image, so the deleted
# files do not stay in a lower layer (smaller image, nothing to find with `docker save`).
FROM scratch AS runtime
COPY --from=base / /
ENV LANG=C.UTF-8 \
    BACKEND_HOST=0.0.0.0 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:/usr/local/bin:/usr/local/sbin:/usr/sbin:/usr/bin:/sbin:/bin"
WORKDIR /app
COPY --from=deps --chown=root:root /app/.venv /app/.venv
COPY --from=builder --chown=root:root /app/app /app/app
COPY --from=builder --chown=root:root /app/alembic.ini /app/alembic.ini
COPY --from=builder --chown=root:root /app/migrations /app/migrations
# Media root /var/media (SHOP-062) is created in the base stage: a named volume mounted
# there inherits its ownership.
USER 10001:10001
EXPOSE 8000
# SIGTERM makes uvicorn (and the worker) drain for up to SHUTDOWN_TIMEOUT_SECONDS, then exit
# (uvicorn re-raises the signal: exit code 143 is a clean stop, 137 would mean SIGKILL).
STOPSIGNAL SIGTERM
# Exec-form CMD: Python is PID 1 and receives the signal directly. Compose sets `init: true`
# (tini) so orphaned children are reaped; `docker run` without --init also works.
HEALTHCHECK --interval=10s --timeout=3s --start-period=10s --retries=3 \
    CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/health/ready', timeout=2)"]
CMD ["python", "-m", "app"]
