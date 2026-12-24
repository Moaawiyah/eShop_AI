#!/usr/bin/env bash
# Restores a db_backup.sh file into one local Compose stack (RELEASE_CHECKLIST.md section 4.1).
#
#   db_restore.sh <project> <file.dump> [--yes] [--other-project]
#
# The backup is restored into a new database while the application keeps running. Only after it has
# been checked are the application containers stopped and the names swapped in one transaction, so the
# live database is at every moment entirely the old or entirely the new one. The old one stays as
# <database>_before_<UTC time>. A dump runs as database superuser: restore only files that
# db_backup.sh wrote and that you kept private. Self-contained: needs no checkout or env file, so it
# is one file, over the usual length because of the clean-up of an interrupted run.
set -euo pipefail

say() { echo "db_restore.sh: $*" >&2; }
die() { say "$*"; exit 1; }
usage="usage: db_restore.sh <project> <file.dump> [--yes] [--other-project]   (projects: docker compose ls)"
project="${1:?$usage}" dump="${2:?$usage}" yes="" other=""
shift 2
for option; do
  case "$option" in --yes) yes=1 ;; --other-project) other=1 ;; *) die "$usage" ;; esac
done
[[ "$project" =~ ^[a-z0-9][a-z0-9_-]*$ ]] || die "'$project' is not a Compose project name"

# Trapped from the start: without a trap bash drops a Ctrl-C that the running docker command handled.
interrupted() { say "interrupted; nothing was changed"; exit "$1"; }
trap 'interrupted 129' HUP
trap 'interrupted 130' INT
trap 'interrupted 143' TERM

find_in_project() { # <service> <docker ps format>
  docker ps --format "$2" --filter "label=com.docker.compose.project=$project" \
    --filter "label=com.docker.compose.service=$1"
}
cid="$(find_in_project postgres '{{.ID}}')"
[[ -n "$cid" && "$cid" != *$'\n'* ]] || die "no single running postgres in project '$project' (docker compose ls)"
db="$(docker exec "$cid" printenv POSTGRES_APP_DB)"
[[ "$db" =~ ^[A-Za-z0-9_-]{1,40}$ ]] || die "unexpected database name '$db'"

[[ -f "$dump" && -s "$dump" ]] || die "$dump is missing or empty; nothing changed"
[[ -O "$dump" && -z "$(find -H "$dump" -prune \( -perm -020 -o -perm -002 \))" ]] ||
  die "$dump is not yours or others may write to it. A dump runs as superuser; nothing changed"
[[ -n "$other" || "${dump##*/}" =~ ^$project-$db-[0-9]{8}T[0-9]{6}Z\.dump$ ]] ||
  die "$dump is not named as a backup of '$project' ($project-$db-<time>.dump; --other-project overrides)"
docker exec -i "$cid" pg_restore -f /dev/null < "$dump" || die "$dump is damaged; nothing changed"
list="$(docker exec -i "$cid" pg_restore --create -l < "$dump")"
archived="$(sed -n 's/^; *dbname: //p' <<< "$list")"
[[ "$archived" = "$db" ]] || die "$dump holds database '$archived', the stack uses '$db'; nothing changed"

query() { docker exec "$cid" psql -U postgres -d "${2:-postgres}" -v ON_ERROR_STOP=1 -Atqc "$1" < /dev/null; }
oid_of() { query "SELECT oid FROM pg_database WHERE datname = '$1'"; }
stamp="$(date -u +%Y%m%d%H%M%S)"
new="${db}_restore_$stamp" aside="${db}_before_$stamp" lock=/tmp/db_restore.lock token="$$-$stamp"
creating="" new_oid="" child="" done="" stopped=""
live="$(oid_of "$db")"

# Long steps run in the background: `wait` is interrupted at once by a signal, whatever the child does.
run() {
  local status=0
  "$@" <&0 &
  child=$!
  wait "$child" || status=$?
  child=""
  return "$status"
}
# For the clean-up: in its own process group, out of reach of a further Ctrl-C (the docker command would
# die of it even though this shell ignores it).
apart() {
  local pid
  set -m
  "$@" < /dev/null &
  pid=$!
  set +m
  while kill -0 "$pid" 2> /dev/null; do wait "$pid"; done
  wait "$pid"
}
finish() {
  local status=$? current
  trap 'status=129' HUP
  trap 'status=130' INT
  trap 'status=143' TERM
  trap '' PIPE
  set +e
  # The short CREATE step is waited for; anything longer is cut off.
  [[ -z "$child" ]] || { [[ -z "$new_oid" ]] || kill "$child"; wait "$child"; } 2> /dev/null
  if [[ -z "$done" && -n "$creating" ]]; then
    [[ -n "$new_oid" ]] || sleep 3
    # Waits behind a swap that is still running, so the state read afterwards is final.
    apart docker exec "$cid" dropdb -U postgres --force --if-exists "$new" > /dev/null 2>&1 ||
      say "could not remove the restore database '$new'; drop it yourself"
  fi
  if [[ -z "$done" && -z "$new_oid" ]]; then
    say "not restored: '$db' is unchanged"
  elif [[ -z "$done" ]]; then
    if ! current="$(apart oid_of "$db")"; then
      if [[ -n "$live" ]]; then
        say "interrupted; '$db' holds the backup if '$aside' exists, otherwise it is unchanged. Check: docker exec $cid psql -U postgres -l"
      else
        say "interrupted; '$db' holds the backup if it exists. Check: docker exec $cid psql -U postgres -l"
      fi
    elif [[ "$current" = "$new_oid" ]]; then
      say "interrupted after the swap: '$db' holds the backup${live:+, the old data is in '$aside'}"
    else
      say "not restored: '$db' is unchanged"
    fi
  fi
  apart docker exec "$cid" sh -c "grep -qx $token $lock/owner && rm -r $lock" > /dev/null 2>&1
  [[ -z "$done" || $status == 0 ]] || say "interrupted after the swap: '$db' holds the backup"
  [[ -z "$stopped" ]] || say "these containers were running and are stopped; start them with: docker start$stopped"
  exit "$status"
}

echo "Project '$project', started from: $(docker inspect \
  -f '{{index .Config.Labels "com.docker.compose.project.config_files"}}' "$cid")"
if [[ -n "$live" ]]; then
  echo "Database '$db' will be replaced by $dump; everything written after that backup will be missing."
else
  echo "There is no database '$db' now; it will be created from $dump."
fi
trap finish EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM
if [[ -z "$yes" ]]; then
  answer=""
  read -r -p "Type the project name to confirm: " answer || true
  [[ "$answer" = "$project" ]] || die "not confirmed"
fi
leftover="$(query "SELECT string_agg(datname, ' ') FROM pg_database WHERE starts_with(datname, '${db}_restore_')")"
[[ -z "$leftover" ]] || say "left over from an earlier restore, drop when no restore runs: $leftover"
docker exec "$cid" sh -c "mkdir $lock && echo $token > $lock/owner" < /dev/null 2> /dev/null ||
  die "another restore of '$project' is running, or one was killed. If none is: docker exec $cid rm -r $lock"

# The new database gets the owner, encoding, privileges and settings recorded in the backup. Only the
# \connect lines go: \restrict stays, it keeps psql from running commands hidden in a dump.
entries="$(grep -E ' (DATABASE|ACL - DATABASE|DATABASE PROPERTIES|COMMENT - DATABASE) ' <<< "$list")" ||
  die "$dump records no database definition"
docker exec -i "$cid" sh -c "cat > $lock/entries" <<< "$entries"
properties="$(docker exec -i "$cid" pg_restore --create -L "$lock/entries" -f - < "$dump" |
  sed -e '/^\\connect /d' -e "s/DATABASE \"\{0,1\}$db\"\{0,1\}\([ ;]\)/DATABASE \"$new\"\1/")"
echo "Restoring into '$new'; the application keeps running."
creating=1
run docker exec -i "$cid" psql -U postgres -d postgres -v ON_ERROR_STOP=1 -q <<< "$properties" > /dev/null
new_oid="$(oid_of "$new")"
[[ -n "$new_oid" ]] || die "could not create '$new'"
run docker exec -i "$cid" pg_restore -U postgres --exit-on-error -d "$new" < "$dump"
check="SELECT count(*) = 1 AND to_regclass('public.users') IS NOT NULL AND to_regclass('public.products')
  IS NOT NULL AND to_regclass('public.orders') IS NOT NULL FROM alembic_version"
[[ "$(query "$check" "$new")" = t ]] || die "'$new' lacks the schema version or core tables"

for service in frontend backend worker migrate; do
  apps="$(find_in_project "$service" '{{.Names}}')" # assigned first: a failure here must stop the run
  for app in $apps; do
    stopped="$stopped $app"
    run docker stop "$app" > /dev/null
  done
done
# Redis first: its sessions must not survive into the restored data, where user IDs are issued again.
caches="$(find_in_project redis '{{.Names}}')"
for redis in $caches; do run docker restart "$redis" > /dev/null; done

swap="ALTER DATABASE \"$new\" RENAME TO \"$db\";"
[[ -z "$live" ]] || swap="ALTER DATABASE \"$db\" RENAME TO \"$aside\"; $swap"
terminate="SELECT pg_terminate_backend(pid) FROM pg_stat_activity
  WHERE datname IN ('$db', '$new') AND pid <> pg_backend_pid()"
for attempt in 1 2 3 4 5; do # a client may reconnect between the two statements
  run docker exec "$cid" psql -U postgres -d postgres -v ON_ERROR_STOP=1 -q \
    -c "$terminate" -c "BEGIN; $swap COMMIT;" > /dev/null && break
  [[ $attempt -lt 5 ]] || die "could not swap the databases: clients keep connecting to '$db'"
  sleep 1
done
done=1

echo "Restored: '$db' holds the backup."
[[ -z "$live" ]] || echo "The old data is kept in '$aside'. It holds personal data: drop it when no longer needed:
  docker compose -p $project exec postgres dropdb -U postgres $aside"
[[ -z "$stopped" ]] || echo "Stopped:$stopped. Start them again with 'docker start$stopped' or as in section 4.1."
stopped=""
