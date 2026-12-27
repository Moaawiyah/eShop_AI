#!/bin/sh
# Redis for local development and CI (SHOP-030, ADR-0012).
#
# Writes the ACL file to tmpfs at start-up so the password never appears in
# process arguments or in the image, then replaces this shell with Redis.
# - The default user is disabled: every client must authenticate.
# - The application user may only touch keys under `eshop:` and may not run
#   administrative or dangerous commands (CONFIG, FLUSHALL, KEYS, DEBUG, ...).
# - Optional: with WATCHDOG_REDIS_PASSWORD, a user for the Watchdog (SHOP-090) that may only PING
#   and read the Gatekeeper's daily counters. Never sessions, carts or conversations.
# - No persistence: sessions and rate-limit counters are ephemeral by design.
set -eu

: "${REDIS_USER:?REDIS_USER must be set}"
[ -n "${REDIS_PASSWORD-}" ] || { echo "REDIS_PASSWORD must be set" >&2; exit 1; }
case "$REDIS_USER$REDIS_PASSWORD" in
  *[[:space:]]*) echo "REDIS_USER and REDIS_PASSWORD must not contain whitespace" >&2; exit 1 ;;
esac

watchdog_user="${WATCHDOG_REDIS_USER:-eshop_watchdog}"
watchdog_password="${WATCHDOG_REDIS_PASSWORD:-}"
case "$watchdog_user$watchdog_password" in
  *[[:space:]]*) echo "WATCHDOG_REDIS_* must not contain whitespace" >&2; exit 1 ;;
esac
if [ "$watchdog_user" = "$REDIS_USER" ]; then
  echo "WATCHDOG_REDIS_USER must differ from REDIS_USER" >&2; exit 1
fi

umask 077
acl_file=/tmp/users.acl
printf 'user default off\nuser %s on >%s resetchannels ~eshop:* +@all -@admin -@dangerous\n' \
  "$REDIS_USER" "$REDIS_PASSWORD" > "$acl_file"
if [ -n "$watchdog_password" ]; then
  printf 'user %s on >%s resetchannels %%R~eshop:gk:ai:*:day:* %%R~eshop:gk:out:*:req:d:* %%R~eshop:gk:out:*:spend:* -@all +ping +mget\n' \
    "$watchdog_user" "$watchdog_password" >> "$acl_file"
fi

exec redis-server \
  --aclfile "$acl_file" \
  --bind 0.0.0.0 \
  --port 6379 \
  --dir /tmp \
  --save "" \
  --appendonly no \
  --maxmemory 64mb \
  --maxmemory-policy volatile-ttl
