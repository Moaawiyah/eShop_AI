# eShop_AI frontend image (SHOP-122 basic, SHOP-075 production). Build context: frontend/.
# `next build` downloads Geist via next/font/google: the build needs network.
# BACKEND_INTERNAL_URL and TRUSTED_PROXY_ADDRESSES are read at runtime; never set at build time.
#
# Target architecture: linux/arm64 and linux/amd64 (multi-arch base index, pinned by digest).

FROM node:26.13.1-alpine@sha256:6bd9ab43c0ec0190ca7b2d193906cb8b7edf6e7f4afa43ddeccd6452710bffb5 AS deps
WORKDIR /app
COPY package.json package-lock.json ./
# Lockfile-exact install; the npm download cache is a BuildKit cache mount, not a layer.
RUN --mount=type=cache,target=/root/.npm \
    npm ci --no-audit --no-fund

FROM node:26.13.1-alpine@sha256:6bd9ab43c0ec0190ca7b2d193906cb8b7edf6e7f4afa43ddeccd6452710bffb5 AS build
WORKDIR /app
ENV NEXT_TELEMETRY_DISABLED=1
COPY --from=deps /app/node_modules ./node_modules
COPY . .
# The Next.js compiler cache survives between builds in a cache mount (faster rebuilds).
RUN --mount=type=cache,target=/app/.next/cache \
    npm run build

FROM node:26.13.1-alpine@sha256:6bd9ab43c0ec0190ca7b2d193906cb8b7edf6e7f4afa43ddeccd6452710bffb5 AS base
# No package managers in the runtime image: the standalone server needs only `node`.
# Security updates of the Alpine packages published since the pinned digest are applied at
# build time (`--no-cache`: no package index stays in the image).
RUN apk upgrade --no-cache \
    && rm -rf /usr/local/lib/node_modules /usr/local/bin/npm /usr/local/bin/npx \
    /usr/local/bin/corepack /opt/yarn-* /usr/local/bin/yarn /usr/local/bin/yarnpkg

# Flattened runtime: the cleaned file system is copied into an empty image, so the deleted
# files do not stay in a lower layer (smaller image, nothing to find with `docker save`).
FROM scratch AS runtime
COPY --from=base / /
ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    HOSTNAME=0.0.0.0 \
    PORT=3000 \
    PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
WORKDIR /app
COPY --from=build --chown=root:root /app/.next/standalone ./
COPY --from=build --chown=root:root /app/.next/static ./.next/static
# Standalone output does not include public/ (demo placeholder images, SHOP-025).
COPY --from=build --chown=root:root /app/public ./public
# Server preloads: JSON logs (NFR-OBS-001), the trusted-proxy boundary for X-Forwarded-For
# (SHOP-040, SECURITY T-19) and the end of kept-alive connections before a stop (SHOP-086).
COPY --from=build --chown=root:root /app/server/*.cjs ./server/
# Everything above is root-owned and read-only for the app user. Writable paths are tmpfs
# mounts at run time: /tmp and /app/.next/cache (Next.js image/data cache; see compose.yaml).
USER node
EXPOSE 3000
# Node is PID 1 (Next.js standalone handles SIGTERM and finishes in-flight requests);
# Compose sets `init: true`.
STOPSIGNAL SIGTERM
HEALTHCHECK --interval=10s --timeout=5s --start-period=15s --retries=3 \
    CMD ["node", "-e", "fetch('http://127.0.0.1:3000/healthz').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))"]
CMD ["node", "--require", "./server/json-logs.cjs", "--require", "./server/trusted-proxy.cjs", "--require", "./server/drain.cjs", "server.js"]
