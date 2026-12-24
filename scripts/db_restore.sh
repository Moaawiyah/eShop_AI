#!/usr/bin/env bash
# Restores a db_backup.sh file into one local Compose stack (RELEASE_CHECKLIST.md section 4.1).
#
#   db_restore.sh <project> <file.dump> [--yes]
#
# Nothing changes until the whole archive has been read and the project confirmed. The current database
# is renamed, not dropped: if the restore fails it gets its name back, and after a success it stays as
# <database>_before_<UTC time> until you drop it. The application containers are stopped (start them
# again with `docker compose up`) and Redis is restarted, which ends all sessions.
# Self-contained: needs no checkout, Compose file or env file.
set -euo pipefail

die() { echo "db_restore.sh: $*" >&2; exit 1; }
usage="usage: db_restore.sh <project> <file.dump> [--yes]   (projects: docker compose ls)"
project="${1:?$usage}" dump="${2:?$usage}" yes="${3:-}"

containers() {
  docker ps -q --filter "label=com.docker.compose.project=$project" --filter "label=com.docker.compose.service=$1"
}
cid="$(containers postgres)"
[[ -n "$cid" && "$cid" != *$'\n'* ]] || die "no single running postgres in project '$project' (docker compose ls)"
db="$(docker exec "$cid" printenv POSTGRES_APP_DB)"
[[ "$db" =~ ^[A-Za-z0-9_-]+$ ]] || die "unexpected database name '$db'"

[[ -f "$dump" && -s "$dump" ]] || die "$dump is missing or empty; nothing changed"
docker exec -i "$cid" pg_restore -f /dev/null < "$dump" || die "$dump is damaged; nothing changed"
archived="$(docker exec -i "$cid" pg_restore -l < "$dump" | sed -n 's/^; *dbname: //p')"
[[ "$archived" = "$db" ]] || die "$dump holds database '$archived', the stack uses '$db'; nothing changed"

echo "Project '$project': database '$db' will be replaced by $dump."
echo "Everything written after that backup will be missing."
if [[ "$yes" != --yes ]]; then
  answer=""
  read -r -p "Type the project name to confirm: " answer || true
  [[ "$answer" = "$project" ]] || die "not confirmed; nothing changed"
fi

sql() { docker exec "$cid" psql -U postgres -d postgres -v ON_ERROR_STOP=1 -q -c "$1"; }
rename() { # no connection may be open on a database that is renamed
  sql "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '$1' AND pid <> pg_backend_pid()" \
    > /dev/null && sql "ALTER DATABASE \"$1\" RENAME TO \"$2\""
}

for service in frontend backend worker migrate; do
  for app in $(containers "$service"); do docker stop "$app" > /dev/null; done
done

aside="${db}_before_$(date -u +%Y%m%d%H%M%S)"
rename "$db" "$aside" || die "could not rename '$db'; it is unchanged (the application is stopped)"
put_back() {
  trap - EXIT INT TERM
  docker exec "$cid" dropdb -U postgres --force --if-exists "$db" && rename "$aside" "$db" ||
    die "restore failed; your data is in database '$aside': drop '$db' and rename '$aside' back"
  die "restore failed; database '$db' is as it was before (the application is stopped)"
}
trap put_back EXIT INT TERM
docker exec -i "$cid" pg_restore -U postgres --create --exit-on-error -d postgres < "$dump" || put_back
trap - EXIT INT TERM

for redis in $(containers redis); do docker restart "$redis" > /dev/null; done # no persistence: sessions end
echo "Restored. Start the application with 'docker compose up' (section 4.1)."
echo "The replaced database is kept as '$aside'. When you no longer need it:"
echo "  docker compose -p $project exec postgres dropdb -U postgres $aside"
