#!/usr/bin/env bash
# Throwaway PostgreSQL and Redis of a CI test job. The images are read from compose.yaml, so there is
# one digest-pinned reference per image and Dependabot's Compose update reaches CI too (SHOP-080).
# Passwords come from the job environment; they are CI-only values, not secrets.
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."
image() { docker compose --env-file .env.example config --images "$1"; }
postgres_image="$(image postgres)"
redis_image="$(image redis)"

docker run -d --name postgres -p 127.0.0.1:5432:5432 \
  -e POSTGRES_USER=postgres -e POSTGRES_PASSWORD=ci-superuser-not-secret "$postgres_image"
# Not the image default: Redis starts with the same ACL script as Compose.
docker run -d --name redis --user redis --read-only --tmpfs /tmp:mode=1777 \
  --cap-drop ALL --security-opt no-new-privileges:true \
  -e REDIS_USER -e REDIS_PASSWORD -e WATCHDOG_REDIS_USER -e WATCHDOG_REDIS_PASSWORD -p 127.0.0.1:6379:6379 \
  -v "$PWD/deployment/docker/redis:/opt/eshop/redis:ro" \
  --entrypoint sh "$redis_image" /opt/eshop/redis/start-redis.sh

wait_for() {
  local name="$1"
  shift
  for _ in $(seq 1 60); do
    if "$@" >/dev/null 2>&1; then return 0; fi
    sleep 1
  done
  echo "ci_start_services: $name did not become ready" >&2
  docker logs "$name" >&2
  return 1
}
redis_ping() {
  docker exec -e REDISCLI_AUTH="$REDIS_PASSWORD" redis redis-cli --user "$REDIS_USER" ping | grep -q PONG
}
# TCP on 127.0.0.1: the temporary server used during initialization listens on the socket only.
wait_for postgres docker exec postgres pg_isready --host=127.0.0.1 --quiet
wait_for redis redis_ping
