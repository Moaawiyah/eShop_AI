#!/usr/bin/env bash
# One-command local launch of the eShop_AI stack (SHOP-076). Local only: it needs Docker and
# no cloud credentials, and it never deploys anything.
#
#   scripts/up.sh [MODE] [OPTIONS]      MODE: local (default) | dev | test | e2e | perf | realworld | down
#
# What `local` does: creates the git-ignored env file with throwaway random secrets if (and only
# if) it does not exist, builds the images, starts the stack (the one-shot `migrate` service
# applies the migrations before the backend starts), optionally seeds the demo catalog and waits
# until every service is healthy. Re-running it is safe: nothing existing is overwritten.
# Details and the mode table: docs/DEVELOPMENT.md section 7.3.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

usage() {
  cat <<'EOF'
Usage: scripts/up.sh [MODE] [OPTIONS]
       scripts/up.sh down [MODE] [OPTIONS]

Modes
  local   (default) full stack from the production images: PostgreSQL, Redis, migrations,
          backend, worker, frontend, local image storage, Mailpit
  dev     infrastructure only (PostgreSQL, Redis, Mailpit) for running backend and frontend natively
  test    disposable PostgreSQL and Redis (data in tmpfs) for integration tests; no applications
  e2e     full stack with the end-to-end override used by CI (tests/e2e/compose.e2e.yaml)
  perf    full stack with the PE-1 container limits, an isolated project, volume and database
  realworld  full stack with the real-product catalog profile, an isolated project, volumes and database
  down    stop a stack (keeps data): `down` = local, or `down test|e2e|perf|dev|realworld`; --purge deletes its volumes

Options
  --seed          load the demo catalog after the stack is healthy (idempotent)
  --no-mail       do not start Mailpit (local, dev, perf: notifications stay off)
  --no-build      reuse existing images instead of building
  --env-file F    env file to use or create (default: .env, .env.<mode> for test, e2e, perf, realworld)
  --project NAME  Compose project name (default: eshop, eshop-test, eshop-e2e, eshop-perf, eshop-realworld)
  --force-project allow --purge on a project name that is not eshop or eshop-<word>
  --init-env-only create the env file if it is missing, then stop
  --purge         with `down`: also delete the named volumes (asks for confirmation)
  --yes           skip the confirmation of --purge
  (--env-file inside the repository must be git-ignored; the project of --purge is never taken from
   an ambient COMPOSE_PROJECT_NAME)
  -h, --help      this text

Environment: IMAGE_TAG (default `local`), and any *_PORT, FRONTEND_PROXY_SUBNET and
FRONTEND_PROXY_IP value exported before the first run is written into a new env file.
The secrets are generated locally, written with mode 600 and never printed.
EOF
}

die() { echo "up.sh: $*" >&2; exit 1; }
say() { echo "==> $*"; }

MODE=local
NEW_ENV=0 SEED=0 MAIL=1 BUILD=1 INIT_ONLY=0 PURGE=0 YES=0 FORCE_PROJECT=0 ENV_FILE="" PROJECT=""
TARGET=""  # the mode `down` applies to
if [[ $# -gt 0 && "$1" != -* ]]; then MODE="$1"; shift; fi
if [[ "$MODE" = down && $# -gt 0 && "$1" != -* ]]; then TARGET="$1"; shift; fi
while [[ $# -gt 0 ]]; do
  case "$1" in
    --seed) SEED=1 ;;
    --no-mail) MAIL=0 ;;
    --no-build) BUILD=0 ;;
    --init-env-only) INIT_ONLY=1 ;;
    --purge) PURGE=1 ;;
    --yes) YES=1 ;;
    --force-project) FORCE_PROJECT=1 ;;
    --env-file) ENV_FILE="${2:?--env-file needs a path}"; shift ;;
    --project) PROJECT="${2:?--project needs a name}"; shift ;;
    -h|--help) usage; exit 0 ;;
    *) usage >&2; die "unknown option: $1" ;;
  esac
  shift
done

COMPOSE_FILES=(-f compose.yaml)
SELECTED="$MODE"
[[ "$MODE" = down ]] && SELECTED="${TARGET:-local}"
case "$SELECTED" in
  local|dev) DEFAULT_ENV=.env DEFAULT_PROJECT=eshop ;;
  test) DEFAULT_ENV=.env.test DEFAULT_PROJECT=eshop-test
        COMPOSE_FILES+=(-f deployment/compose/compose.test.yaml) ;;
  e2e) DEFAULT_ENV=.env.e2e DEFAULT_PROJECT=eshop-e2e
       COMPOSE_FILES+=(-f tests/e2e/compose.e2e.yaml) ;;
  perf) DEFAULT_ENV=.env.perf DEFAULT_PROJECT=eshop-perf
        COMPOSE_FILES+=(-f deployment/compose/compose.perf.yaml) ;;
  realworld) DEFAULT_ENV=.env.realworld DEFAULT_PROJECT=eshop-realworld
             COMPOSE_FILES+=(-f deployment/compose/compose.realworld.yaml) ;;
  *) usage >&2; die "unknown mode: $SELECTED" ;;
esac
[[ "$MODE" = test || "$MODE" = perf ]] && MAIL=0  # no mail catcher in these modes
[[ "$MODE" = perf && "$SEED" = 1 ]] && die "--seed loads the storefront demo data, which the perf database refuses; load the performance dataset instead (docs/DEVELOPMENT.md section 8.2)"
ENV_FILE="${ENV_FILE:-${ESHOP_ENV_FILE:-$DEFAULT_ENV}}"
if [[ "$PURGE" = 1 ]]; then  # deleting data: never trust an ambient COMPOSE_PROJECT_NAME
  PROJECT="${PROJECT:-$DEFAULT_PROJECT}"
else
  PROJECT="${PROJECT:-${COMPOSE_PROJECT_NAME:-$DEFAULT_PROJECT}}"
fi
if [[ "$PURGE" = 1 && "$FORCE_PROJECT" != 1 && ! "$PROJECT" =~ ^eshop(-[a-z0-9]+)?$ ]]; then
  die "--purge refuses project '$PROJECT' (expected eshop or eshop-<word>); pass --force-project if you are sure"
fi
[[ "$ENV_FILE" = /* ]] || ENV_FILE="$ROOT/$ENV_FILE"
# A secrets file inside the repository must be ignored by Git, or it could be committed by accident.
if [[ "$ENV_FILE" == "$ROOT"/* ]] && command -v git >/dev/null && git rev-parse --git-dir >/dev/null 2>&1; then
  git check-ignore -q -- "$ENV_FILE" || die "$ENV_FILE is inside the repository but not ignored by Git; use .env, .env.<name> or a path outside the checkout"
fi

rand_hex() { head -c "$1" /dev/urandom | od -An -vtx1 | tr -d ' \n'; }
rand_fernet_key() { head -c 32 /dev/urandom | base64 | tr '+/' '-_' | tr -d '\n'; }

# Replace `KEY=...` in the new env file.
set_key() {
  local key="$1" value="$2" file="$3" tmp
  tmp="$(mktemp "${file}.XXXXXX")"
  # The value travels in the environment of awk, never in its argument list (visible in `ps`).
  SET_KEY="$key" SET_VALUE="$value" awk 'BEGIN{FS=OFS="="; k=ENVIRON["SET_KEY"]; v=ENVIRON["SET_VALUE"]}
    $1==k && !done {print k "=" v; done=1; next} {print}' "$file" >"$tmp"
  grep -q "^${key}=" "$tmp" || printf '%s=%s\n' "$key" "$value" >>"$tmp"
  mv "$tmp" "$file"
}

create_env_file() {
  [[ -f .env.example ]] || die ".env.example not found (run from a repository checkout)"
  say "Creating $ENV_FILE with throwaway local secrets (never overwritten; git-ignored)"
  local tmp
  umask 077
  tmp="$(mktemp "${ENV_FILE}.XXXXXX")"
  cp .env.example "$tmp"
  local name
  for name in POSTGRES_PASSWORD POSTGRES_MIGRATION_PASSWORD POSTGRES_SUPERUSER_PASSWORD REDIS_PASSWORD; do
    set_key "$name" "$(rand_hex 24)" "$tmp"
  done
  set_key NOTIFICATION_ENCRYPTION_KEY "$(rand_fernet_key)" "$tmp"
  # 256 bits, required when the assistant is enabled; the backend also wants at least 12 distinct characters.
  local salt
  salt="$(rand_hex 32)"
  while [[ "$(printf '%s' "$salt" | fold -w1 | sort -u | wc -l)" -lt 12 ]]; do salt="$(rand_hex 32)"; done
  set_key AI_KEY_SALT "$salt" "$tmp"
  local port="${FRONTEND_PORT:-3000}"
  # The browser origin must be allowed whether the storefront is opened as 127.0.0.1 or localhost.
  set_key ALLOWED_ORIGINS "http://127.0.0.1:${port},http://localhost:${port}" "$tmp"
  set_key APP_PUBLIC_URL "http://127.0.0.1:${port}" "$tmp"
  # The shopping assistant runs on the deterministic mock provider: no network, no key, no cost.
  set_key FEATURE_AI_ASSISTANT true "$tmp"
  set_key LLM_PROVIDER mock "$tmp"
  if [[ "$MAIL" = 1 ]]; then
    set_key FEATURE_NOTIFICATIONS true "$tmp"
    set_key MAIL_CATCHER_HOST mailpit "$tmp"
  fi
  for name in POSTGRES_PORT REDIS_PORT BACKEND_PORT FRONTEND_PORT MAIL_SMTP_PORT MAIL_UI_PORT \
    FRONTEND_PROXY_SUBNET FRONTEND_PROXY_IP; do
    if [[ -n "${!name:-}" ]]; then set_key "$name" "${!name}" "$tmp"; fi
  done
  if [[ -n "${FRONTEND_PROXY_IP:-}" ]]; then set_key FORWARDED_ALLOW_IPS "$FRONTEND_PROXY_IP" "$tmp"; fi
  # Atomic, and never over an existing file: `ln` fails if the target appeared meanwhile.
  if ln "$tmp" "$ENV_FILE" 2>/dev/null; then
    rm -f "$tmp"
  else
    rm -f "$tmp"
    die "$ENV_FILE appeared while it was being created; not overwriting it"
  fi
}

if [[ "$MODE" != down ]]; then
  if [[ -e "$ENV_FILE" ]]; then say "Using the existing $ENV_FILE (not modified)"; else create_env_file; NEW_ENV=1; fi
  [[ "$INIT_ONLY" = 1 ]] && exit 0
else
  [[ -e "$ENV_FILE" ]] || die "no env file at $ENV_FILE: nothing to stop for this mode"
fi

# An env file from before SHOP-082 lacks the assistant's HMAC key; say so instead of failing in `migrate`.
if [[ "$MODE" != down && "$MODE" != dev && "$MODE" != test ]]; then
  assistant="$(grep -E '^FEATURE_AI_ASSISTANT=' "$ENV_FILE" | tail -1 | cut -d= -f2- || true)"
  assistant="${FEATURE_AI_ASSISTANT:-$assistant}"
  if [[ "$assistant" = true ]] && [[ -z "${AI_KEY_SALT:-}" ]] && ! grep -Eq '^AI_KEY_SALT=.+' "$ENV_FILE"; then
    die "$ENV_FILE enables the assistant but has no AI_KEY_SALT. Add one (never commit it): python3 -c \"import secrets; print('AI_KEY_SALT=' + secrets.token_hex(32))\" >> $ENV_FILE"
  fi
fi

command -v docker >/dev/null || die "Docker is required (https://www.docker.com/products/docker-desktop/)"
docker compose version >/dev/null 2>&1 || die "Docker Compose v2 is required (docker compose ...)"
docker info >/dev/null 2>&1 || die "the Docker daemon is not running"

export ESHOP_ENV_FILE="$ENV_FILE"
dc() { docker compose -p "$PROJECT" "${COMPOSE_FILES[@]}" --env-file "$ENV_FILE" "$@"; }
export COMPOSE_PROFILES="${COMPOSE_PROFILES:-}"
if [[ ( "$MAIL" = 1 && "$MODE" != test ) || "$MODE" = down ]]; then  # `down` must also see Mailpit
  export COMPOSE_PROFILES="${COMPOSE_PROFILES:+$COMPOSE_PROFILES,}mail"
fi

env_value() { # read one non-secret value from the env file (shell environment wins, as in Compose)
  local key="$1" default="$2" current
  current="${!key:-}"
  if [[ -z "$current" ]]; then current="$(grep -E "^${key}=" "$ENV_FILE" | tail -1 | cut -d= -f2- || true)"; fi
  echo "${current:-$default}"
}

if [[ "$MODE" = down ]]; then
  if [[ "$PURGE" = 1 ]]; then
    if [[ "$YES" != 1 ]]; then
      [[ -t 0 ]] || die "--purge deletes the volumes of project '$PROJECT'; pass --yes to confirm non-interactively"
      read -r -p "Delete ALL data volumes of project '$PROJECT'? Type the project name to confirm: " answer
      [[ "$answer" = "$PROJECT" ]] || die "not confirmed; nothing deleted"
    fi
    dc down --volumes --remove-orphans
  else
    dc down --remove-orphans
  fi
  exit 0
fi

# New secrets cannot open an existing database volume: PostgreSQL keeps the passwords of its first start.
if [[ "$NEW_ENV" = 1 ]] && [[ "$MODE" != down ]]; then
  stale="$(docker volume ls -q --filter "label=com.docker.compose.project=$PROJECT" \
    --filter "label=com.docker.compose.volume=postgres-data" 2>/dev/null || true)"
  if [[ -n "$stale" ]]; then
    die "project '$PROJECT' already has a database volume created with other passwords. Restore the old env file, pick another --project, or delete the old data with: scripts/up.sh down --project $PROJECT --purge (then re-run)"
  fi
fi

SERVICES=()
case "$MODE" in
  dev) SERVICES=(postgres redis); [[ "$MAIL" = 1 ]] && SERVICES+=(mailpit) ;;
  test) SERVICES=(postgres redis) ;;
esac

if [[ ${#SERVICES[@]} -eq 0 && "$BUILD" = 1 ]]; then
  say "Building the images (tag ${IMAGE_TAG:-local})"
  dc build --quiet >/dev/null
fi
say "Starting the $MODE stack as Compose project '$PROJECT' and waiting for health"
dc up -d --wait --wait-timeout 300 ${SERVICES[@]+"${SERVICES[@]}"}

if [[ "$SEED" = 1 ]]; then
  [[ ${#SERVICES[@]} -eq 0 ]] || die "--seed needs an application stack (modes local, e2e, perf, realworld)"
  DATASET=demo
  [[ "$MODE" = realworld ]] && DATASET=realworld  # taxonomy only: products come from the verified import
  say "Seeding the $DATASET catalog (idempotent)"
  dc run --rm --no-deps backend python -m app.seed "$DATASET" >/dev/null
fi

say "Status"
dc ps --format 'table {{.Service}}\t{{.Status}}\t{{.Ports}}'
FRONT="$(env_value FRONTEND_PORT 3000)"
MODE_HINT="--env-file $(basename "$ENV_FILE") --project $PROJECT"
case "$MODE" in
  dev|test)
    echo "Infrastructure is up (PostgreSQL 127.0.0.1:$(env_value POSTGRES_PORT 5432), Redis 127.0.0.1:$(env_value REDIS_PORT 6379))."
    echo "Run the backend and frontend natively: docs/DEVELOPMENT.md sections 2.2 and 7.3." ;;
  *)
    echo "Storefront:  http://127.0.0.1:${FRONT}   (status page: /status)"
    echo "Backend API: http://127.0.0.1:$(env_value BACKEND_PORT 8000)/api/v1/docs"
    [[ "$MAIL" = 1 && "$MODE" != perf ]] && echo "Mailpit:     http://127.0.0.1:$(env_value MAIL_UI_PORT 8025)"
    [[ "$MODE" = realworld ]] && echo "Products:    import the verified manifest (docs/DEVELOPMENT.md section 7.4)"
    echo "Stop:        scripts/up.sh down $MODE_HINT" ;;
esac
