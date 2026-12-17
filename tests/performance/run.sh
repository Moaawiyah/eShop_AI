#!/usr/bin/env bash
# PE-1 performance baseline runner (SHOP-081, PRD 14.1). Local only: it starts a Compose project
# bound to 127.0.0.1, seeds an isolated `eshop_perf` database, runs k6 from a digest-pinned image
# and collects small JSON summaries. It never deletes volumes or images and never prunes.
#
#   tests/performance/run.sh stack-up | rebuild SERVICE | seed | load N | assistant N | concurrency N | import N |
#                            lighthouse | inp | all | summary | stack-stop
#
# Environment (all optional): PERF_PROJECT (Compose project, default eshop-perf), PERF_IMAGE_TAG
# (default perf, never `local`), PERF_PORT_BASE (six consecutive host ports, default 18700),
# PERF_WORK_DIR (private files and large raw output; default ~/.eshop-perf/<project>),
# PERF_OUT_DIR (small summaries, default docs/evaluations/raw), PERF_LIMITS_FILE (extra Compose file
# with the PE-1 container limits until the Compose perf profile provides them),
# PERF_MAX_LOAD / PERF_MAX_FOREIGN_CPU (quiet-machine gate), PERF_QUIET_WAIT_MIN (default 0: fail
# at once when busy), PERF_SMOKE=1 (shortened durations for a functional check, never reported).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
PERF="$ROOT/tests/performance"
PROJECT="${PERF_PROJECT:-eshop-perf}"
TAG="${PERF_IMAGE_TAG:-perf}"
BASE="${PERF_PORT_BASE:-18700}"
WORK="${PERF_WORK_DIR:-$HOME/.eshop-perf/$PROJECT}"
OUT="${PERF_OUT_DIR:-$ROOT/docs/evaluations/raw}"
ENV_FILE="$WORK/stack.env"
K6_IMAGE="grafana/k6@sha256:3d8e5c7f1d53ec59408c2ffbd9943602a0985ffcbd4a2430ec00f3ffca89796e" # v2.4.0
PORT_BACKEND=$BASE; PORT_FRONTEND=$((BASE + 1)); PORT_PG=$((BASE + 2)); PORT_REDIS=$((BASE + 3))
SMOKE="${PERF_SMOKE:-0}"
[ "$TAG" != "local" ] || { echo "refusing the shared image tag :local" >&2; exit 2; }

log() { printf '[perf] %s\n' "$*"; }

make_env() { # private env file; never overwritten, never printed
  mkdir -p "$WORK" "$OUT"; chmod 700 "$WORK"
  [ -f "$ENV_FILE" ] && return 0
  secret() { openssl rand -base64 36 | tr -dc 'A-Za-z0-9' | head -c 28; }
  ( umask 077
    cat > "$ENV_FILE" <<ENV
POSTGRES_SUPERUSER_PASSWORD=$(secret)
POSTGRES_PASSWORD=$(secret)
POSTGRES_MIGRATION_PASSWORD=$(secret)
REDIS_PASSWORD=$(secret)
PERF_CUSTOMER_PASSWORD=$(secret)
ESHOP_ADMIN_PASSWORD=$(secret)
BACKEND_PORT=$PORT_BACKEND
FRONTEND_PORT=$PORT_FRONTEND
POSTGRES_PORT=$PORT_PG
REDIS_PORT=$PORT_REDIS
MAIL_SMTP_PORT=$((BASE + 4))
MAIL_UI_PORT=$((BASE + 5))
FRONTEND_PROXY_SUBNET=${PERF_SUBNET:-172.31.81.0/24}
FRONTEND_PROXY_IP=${PERF_SUBNET_IP:-172.31.81.10}
PERF_IMAGE_TAG=$TAG
PERF_FRONTEND_ORIGIN=http://127.0.0.1:$PORT_FRONTEND
ENV
  )
}

dc() {
  local files=(-f "$ROOT/compose.yaml" -f "$PERF/compose.perf.yaml")
  local extra; IFS=: read -ra extra <<< "${PERF_LIMITS_FILE:-}"
  for f in "${extra[@]:-}"; do [ -n "$f" ] && files+=(-f "$f"); done
  docker compose --project-name "$PROJECT" --env-file "$ENV_FILE" "${files[@]}" "$@"
}

with_env() { ( set -a; . "$ENV_FILE"; set +a; "$@" ); }
git_sha() { git -C "$ROOT" rev-parse --short=12 HEAD; }

stack_up() {
  make_env
  log "building images eshop-ai-{backend,frontend}:$TAG"
  dc build backend frontend
  dc up -d --wait --wait-timeout 300
  docker compose --project-name "$PROJECT" ps --format '{{.Name}} {{.Status}}'
}

seed() {
  make_env
  log "seeding eshop_perf (10,000 products, 500 customers, 5,000 orders; seed ${PERF_SEED:-20261201})"
  with_env bash -c '
    export POSTGRES_HOST=127.0.0.1 POSTGRES_DB=eshop_perf APP_ENV=development REDIS_HOST=127.0.0.1
    export REDIS_USER=eshop_app POSTGRES_USER=eshop_app
    cd "$1/backend" && unset VIRTUAL_ENV && uv sync --locked -q
    uv run python -m perf load --commerce --seed "${PERF_SEED:-20261201}"
    uv run python -m perf workload --seed "${PERF_SEED:-20261201}" --output "$2/workload.json"
  ' _ "$ROOT" "$WORK"
  docker exec "$PROJECT-postgres-1" psql -U postgres -d eshop_perf -q -c "ANALYZE"
  with_env dc exec -T -e ESHOP_ADMIN_PASSWORD backend python -m app.manage create-admin \
    --email perf-admin@eshop.invalid --display-name "Perf Admin" || log "administrator exists"
}

quiet_gate() { # label file: record the background load; wait or fail when the machine is busy
  local waited=0 limit=$(( ${PERF_QUIET_WAIT_MIN:-0} * 60 ))
  while ! python3 -I "$PERF/tools/background.py" --project "$PROJECT" --label "$1" --output "$2" \
      --max-load "${PERF_MAX_LOAD:-2.0}" --max-foreign-cpu "${PERF_MAX_FOREIGN_CPU:-100}"; do
    [ "${PERF_ALLOW_BUSY:-0}" = 1 ] && { log "machine busy: measuring anyway (recorded)"; return 0; }
    [ "$waited" -ge "$limit" ] && { log "machine not quiet: aborting (see $2)"; return 3; }
    sleep 30; waited=$((waited + 30))
  done
}

sampler_start() { # CPU of the perf containers, other containers and host processes, every 10 s
  python3 -I "$PERF/tools/sampler.py" --project "$PROJECT" --csv "$WORK/load-$1.csv" \
    --summary "$OUT/background-$1-during.json" &
  SAMPLER=$!
}
sampler_stop() { kill "$SAMPLER" 2>/dev/null || true; wait "$SAMPLER" 2>/dev/null || true; }

k6_run() { # script, run number, extra docker -e flags...
  local script=$1 run=$2; shift 2
  local k6env="$WORK/k6.env"
  ( umask 077; { grep '^PERF_CUSTOMER_PASSWORD=' "$ENV_FILE"; echo "RUN=$run"; echo "SEED=${PERF_SEED:-20261201}"
      echo "WORKLOAD_FILE=/data/workload.json"; echo "DEBUG_ERRORS=${PERF_DEBUG:-0}"; echo "EVAL_QUERIES_FILE=/data/eval_queries.json"
      echo "SMOKE=$SMOKE"; } > "$k6env" )
  docker run --rm --name "$PROJECT-k6" --network "${PROJECT}_default" --user "$(id -u):$(id -g)" \
    --env-file "$k6env" "$@" \
    -v "$PERF/k6:/scripts:ro" -v "$OUT:/out" -v "$WORK/workload.json:/data/workload.json:ro" \
    -v "$ROOT/tests/ai/data/eval_queries.json:/data/eval_queries.json:ro" \
    "$K6_IMAGE" run --quiet --no-usage-report /scripts/"$script"
}

timed_test() { # name run script docker-e-flags...
  local name=$1 run=$2 script=$3; shift 3
  quiet_gate "$name-run$run-before" "$OUT/background-$name-run$run-before.json"
  sampler_start "$name-run$run"
  local status=0
  k6_run "$script" "$run" -e "BASE_URL=http://backend:8000" "$@" 2>&1 | tee "$WORK/k6-$name-run$run.log" || status=$?
  sampler_stop
  python3 -I "$PERF/tools/background.py" --project "$PROJECT" --label "$name-run$run-after" \
    --output "$OUT/background-$name-run$run-after.json" --max-load 999 --max-foreign-cpu 99999 || true
  return 0
}

psql_perf() { docker exec -i "$PROJECT-postgres-1" psql --no-psqlrc -U postgres -d eshop_perf -At -v ON_ERROR_STOP=1 "$@"; }

concurrency() { # 50 simultaneous purchases of one product with 10 units, verified in the database
  local run=$1 product since
  product=$(python3 -I -c "import json,sys; print(json.load(open(sys.argv[1]))['products'][int(sys.argv[2])]['id'])" "$WORK/workload.json" "$run")
  psql_perf -c "update inventory_items set on_hand = 10, low_stock_threshold = 3 where product_id = $product" > /dev/null
  since=$(psql_perf -c "select clock_timestamp()")
  quiet_gate "checkout-run$run-before" "$OUT/background-checkout-run$run-before.json"
  k6_run checkout-concurrency.js "$run" -e BASE_URL=http://backend:8000 -e ATTEMPTS=50 -e PRODUCT_ID="$product" \
    -e CUSTOMER_OFFSET=$((50 * run)) 2>&1 | tee "$WORK/k6-checkout-run$run.log" || true
  python3 -I "$PERF/tools/verify_checkout.py" --container "$PROJECT-postgres-1" --product-id "$product" \
    --since "$since" --log "$WORK/k6-checkout-run$run.log" --output "$OUT/checkout-verify-run$run.json"
}

import_run() {
  quiet_gate "import-run$1-before" "$OUT/background-import-run$1-before.json"
  sampler_start "import-run$1"
  local status=0
  with_env python3 -I "$PERF/tools/import_run.py" --base "http://127.0.0.1:$PORT_BACKEND" \
    --email perf-admin@eshop.invalid --run "$1" --records "${PERF_IMPORT_RECORDS:-10000}" \
    --output "$OUT/import-run$1.json" || status=$?
  sampler_stop
  return $status
}

browser_tests() { # lighthouse | inp
  local tool=$1 slug
  slug=$(python3 -I -c "import json,sys; print(json.load(open(sys.argv[1]))['products'][0]['slug'])" "$WORK/workload.json")
  quiet_gate "$tool-before" "$OUT/background-$tool-before.json"
  ( cd "$PERF" && [ -d node_modules ] || npm ci --no-audit --no-fund )
  sampler_start "$tool"
  local status=0
  node "$PERF/$tool/$( [ "$tool" = lighthouse ] && echo run || echo measure ).mjs" \
    --base "http://127.0.0.1:$PORT_FRONTEND" --category perf-laptops --product "$slug" \
    --out "$OUT" --raw "$WORK/raw" --runs "${PERF_BROWSER_RUNS:-3}" || status=$?
  sampler_stop
  return $status
}

environment() {
  python3 -I "$PERF/tools/environment.py" --project "$PROJECT" --root "$ROOT" --k6-image "$K6_IMAGE" \
    --seed "${PERF_SEED:-20261201}" --output "$OUT/environment.json"
}

summary() { python3 -I "$PERF/tools/summarize.py" "$OUT" --output "$OUT/summary.json"; }

all() { # the complete baseline: three runs of every test, then the browser measurements
  environment
  for n in 1 2 3; do timed_test api-load "$n" api-load.js; done
  for n in 1 2 3; do assistant_run "$n"; done
  for n in 1 2 3; do concurrency "$n" || true; done # a failed check is recorded in the JSON
  browser_tests lighthouse || true; browser_tests inp || true
  for n in 1 2 3; do import_run "$n" || true; done # last: every import adds 10,000 products
  environment; summary || true
}

assistant_run() {
  timed_test assistant "$1" assistant.js -e WARMUP_S="${PERF_AI_WARMUP_S:-120}" -e RAMP_UP_S=0 -e RAMP_DOWN_S=0 \
    -e STEADY_S="${PERF_AI_STEADY_S:-300}" -e AI_VUS=5
}

usage() { sed -n '2,16p' "$0"; }

case "${1:-}" in
  stack-up) stack_up ;;
  seed) seed ;;
  load) timed_test api-load "${2:?run number}" api-load.js ;;
  assistant) assistant_run "${2:?run number}" ;;
  lighthouse|inp) browser_tests "$1" ;;
  environment) environment ;;
  summary) summary ;;
  all) all ;;
  concurrency) concurrency "${2:?run number}" ;;
  import) import_run "${2:?run number}" ;;
  rebuild) make_env; dc build "${@:2}"; dc up -d --wait "${@:2}" ;; # e.g. rebuild frontend
  stack-stop) make_env; dc stop ;;
  *) usage; exit 2 ;;
esac
