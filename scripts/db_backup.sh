#!/usr/bin/env bash
# Verified backup of the database of one local Compose stack (RELEASE_CHECKLIST.md section 4.1).
#
#   db_backup.sh <project> [directory, default ~/eshop-backups]
#
# Writes <project>-<database>-<UTC time>.dump (mode 600, it holds account data) and prints its path.
# The file appears only after pg_dump succeeded and the whole archive could be read back; an existing
# file or symlink is never touched. Restore only your own, private files. Self-contained: needs no checkout, Compose file or env file.
set -euo pipefail
umask 077

die() { echo "db_backup.sh: $*" >&2; exit 1; }
project="${1:?usage: db_backup.sh <project> [directory]   (projects: docker compose ls)}"
dir="${2:-$HOME/eshop-backups}"

cid="$(docker ps -q --filter "label=com.docker.compose.project=$project" \
  --filter "label=com.docker.compose.service=postgres")"
[[ -n "$cid" && "$cid" != *$'\n'* ]] || die "no single running postgres in project '$project' (docker compose ls)"
db="$(docker exec "$cid" printenv POSTGRES_APP_DB)"
[[ "$db" =~ ^[A-Za-z0-9_-]{1,40}$ ]] || die "unexpected database name '$db'"

mkdir -p "$dir"
file="$(cd "$dir" && pwd)/$project-$db-$(date -u +%Y%m%dT%H%M%SZ).dump"
tmp="$(mktemp "$file.XXXXXX")"
trap 'rm -f "$tmp"' EXIT
docker exec "$cid" pg_dump -U postgres -Fc "$db" > "$tmp" || die "pg_dump failed; no backup was written"
# Reads and converts every entry and data block, without touching any database.
[[ -s "$tmp" ]] && docker exec -i "$cid" pg_restore -f /dev/null < "$tmp" ||
  die "the dump cannot be read back; no backup was written"
# `ln` alone would follow a symlink to a directory.
[[ ! -e "$file" && ! -L "$file" ]] && ln "$tmp" "$file" || die "$file already exists; not overwriting it"
echo "$file"
