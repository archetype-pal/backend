#!/usr/bin/env bash
# Copy the local PostgreSQL 18 volume into a new PostgreSQL 19 volume: every database
# and role. The old volume is only read. If anything fails, the new one is removed.
set -euo pipefail
cd "$(dirname "$0")/.."

project="${COMPOSE_PROJECT_NAME:-archetype-dev}"
old="${project}_postgres18" new="${project}_postgres19"
from="${project}-upgrade-from-18" to="${project}-upgrade-to-19"
user="$(sed -n 's/^POSTGRES_USER=//p' config/.env | tail -n1 | tr -d "\"'")"
dump="backups/postgres-18-$(date +%Y%m%d-%H%M%S).sql"

exists() { docker volume inspect "$1" >/dev/null 2>&1; }
die() { echo "ERROR: $*" >&2; exit 1; }

exists "$old" || die "There is no ${old} volume to copy. Just run: just up"
! exists "$new" || die "${new} already exists, so nothing was changed.
If it is empty because something started too early: just down && docker volume rm ${new}"

finished=false
finish() {
    set +e
    trap '' HUP INT TERM
    docker stop "$from" "$to" >/dev/null 2>&1
    docker rm "$from" "$to" >/dev/null 2>&1
    [ "$finished" = true ] && exit 0
    docker volume rm "$new" >/dev/null 2>&1
    echo "ERROR: the copy did not finish. ${old} still has all your data." >&2
    exit 1
}
trap finish EXIT
trap 'exit 130' HUP INT TERM

start() { # container, volume, major version
    docker run -d --name "$1" -v "$2:/var/lib/postgresql" -e "PGDATA=/var/lib/postgresql/$3/docker" \
        -e POSTGRES_USER="$user" -e POSTGRES_DB=postgres -e POSTGRES_PASSWORD=unused \
        "postgres:$3-bookworm" >/dev/null
    for _ in $(seq 60); do
        # Over TCP: while a new volume is set up, a temporary server answers on the socket.
        docker exec "$1" pg_isready -q -h 127.0.0.1 && return
        sleep 1
    done
    docker logs "$1" >&2
    die "PostgreSQL $3 did not start; its log is above."
}

echo "Stopping the dev stack"
docker compose --env-file config/.env stop
[ -z "$(docker ps -q --filter "volume=$old")" ] || die "A container still uses ${old}."

echo "Copying everything out of PostgreSQL 18, to ${dump}"
mkdir -p backups
start "$from" "$old" 18
docker exec "$from" pg_dumpall -U "$user" >"$dump"
docker stop "$from" >/dev/null

echo "Loading it into PostgreSQL 19"
docker volume create --label "com.docker.compose.project=$project" \
    --label com.docker.compose.volume=postgres19 "$new" >/dev/null
start "$to" "$new" 19
# A new server already has its superuser. The dump's next line gives it its old password.
LC_ALL=C grep -avxF -e "CREATE ROLE ${user};" -e "CREATE ROLE \"${user}\";" "$dump" |
    docker exec -i "$to" psql -U "$user" -d postgres -v ON_ERROR_STOP=1 -q >/dev/null
docker exec "$to" vacuumdb -q -U "$user" --all --analyze-only
finished=true
echo "Done. Start the stack with: just up. Once you are happy with it, remove the old data: docker volume rm ${old}"
