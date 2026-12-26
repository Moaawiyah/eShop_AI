#!/bin/sh
# Redis for local development and CI (SHOP-030, ADR-0012).
#
# Writes the ACL file to tmpfs at start-up so the password never appears in
# process arguments or in the image, then replaces this shell with Redis.
# - The default user is disabled: every client must authenticate.
# - The application user may only touch keys under `eshop:` and may not run
#   administrative or dangerous commands (CONFIG, FLUSHALL, KEYS, DEBUG, ...).
# - No persistence: sessions and rate-limit counters are ephemeral by design.
set -eu

: "${REDIS_USER:?REDIS_USER must be set}"
[ -n "${REDIS_PASSWORD-}" ] || { echo "REDIS_PASSWORD must be set" >&2; exit 1; }
case "$REDIS_USER$REDIS_PASSWORD" in
  *[[:space:]]*) echo "REDIS_USER and REDIS_PASSWORD must not contain whitespace" >&2; exit 1 ;;
esac

umask 077
acl_file=/tmp/users.acl
printf 'user default off\nuser %s on >%s resetchannels ~eshop:* +@all -@admin -@dangerous\n' \
  "$REDIS_USER" "$REDIS_PASSWORD" > "$acl_file"

exec redis-server \
  --aclfile "$acl_file" \
  --bind 0.0.0.0 \
  --port 6379 \
  --dir /tmp \
  --save "" \
  --appendonly no \
  --maxmemory 64mb \
  --maxmemory-policy volatile-ttl
