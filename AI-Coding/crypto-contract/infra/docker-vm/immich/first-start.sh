#!/usr/bin/env bash
# ============================================================================
# Project: J. Apps - AI-Coding Tooling
# Module: AI-Coding/crypto-contract / infra/docker-vm/immich/first-start.sh
# Author: J. Apps (JohnV2002 / Sodakiller1)
# Version: 0.9.0
# Description: First start of Immich on the workload VM with the data copied from the NAS, on the
#   version it had there. The copied database still has the old password: set the one from OpenBao,
#   start, count, and compare every original with its checksum. Nothing is deleted or moved.
# New in v0.9.0: first version.
# Copyright (c) 2026 J. Apps - Licensed under the MIT License.
# ============================================================================
#
# Usage on the workload VM: sudo bash first-start.sh   (can be repeated)
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONF="${CONF:-/etc/japps/projects/immich.conf}"
SECRETS="${SECRETS:-/run/japps/immich/.env}"
WAIT_STEPS="${WAIT_STEPS:-150}"
OWNER="${OWNER:-100000}" # root of the containers (userns-remap)
UNIT="japps-project@immich.service"
FOLDERS=(upload thumbs library profile encoded-video backups ml-cache)

say() { printf '\n==> %s\n' "$*"; }
die() { printf 'FAILED: %s\n' "$*" >&2; exit 1; }

[[ "$(id -u)" = 0 ]] || die "run it with sudo"
[[ -r "$CONF" ]] || die "$CONF is missing"
while IFS='=' read -r name value; do
    case "$name" in
        [A-Z]*) export "$name=$value" ;;
        *) ;; # comment or empty line
    esac
done < "$CONF"
: "${DIR:?missing in the settings}" "${COMPOSE_FILES:?missing in the settings}" "${APP_DATA:?missing in the settings}"

# shellcheck disable=SC2086 # COMPOSE_FILES holds several words, like in the unit
compose() { (cd "$DIR" && docker compose -p immich $COMPOSE_FILES "$@"); }
sql() { docker exec -i immich-postgres psql -X -q -v ON_ERROR_STOP=1 -U immich -d immich -At "$@"; }

wait_healthy() {
    local container="$1" step state=missing
    for ((step = 0; step < WAIT_STEPS; step++)); do
        state="$(docker inspect -f '{{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "$container" 2>/dev/null || echo missing)"
        case "$state" in
            "running healthy") return 0 ;;
            exited*|dead*) break ;;
            *) ;; # still starting
        esac
        sleep 2
    done
    echo "$container did not become healthy ($state). Its last lines:" >&2
    docker logs --tail 20 "$container" >&2 || true
    return 1
}

finish() {
    local code=$?
    trap - EXIT
    if [[ "$code" != 0 && "${RUNS:-no}" = no ]]; then
        compose stop || true
        echo "Immich was stopped again. The photos were not touched." >&2
    fi
    exit "$code"
}
trap finish EXIT

say "Checking the copied folders"
[[ -f "$APP_DATA/postgres/PG_VERSION" ]] || die "the database folder is missing"
for folder in "${FOLDERS[@]}"; do
    [[ -d "$APP_DATA/$folder" ]] || die "folder $folder is missing"
    foreign="$(find "$APP_DATA/$folder" ! -user "$OWNER" | wc -l)"
    [[ "$foreign" = 0 ]] || die "$foreign entries in $folder belong to somebody else than the container"
done
echo "all there"

say "Database"
japps-secrets immich
grep -q '^IMMICH_DB_PASSWORD=.\{20,\}' "$SECRETS" || die "IMMICH_DB_PASSWORD is missing in OpenBao"
compose up -d postgres
wait_healthy immich-postgres
# Through standard input: the password shows up in no process list and no log.
python3 -I - "$SECRETS" <<'P' | sql
import sys
lines = open(sys.argv[1], encoding="utf-8").read().splitlines()
password = next(line.partition("=")[2] for line in lines if line.startswith("IMMICH_DB_PASSWORD="))
# crypto-contract: allow CC-LOG-001 This goes into psql's standard input, not to a terminal or log.
print("ALTER USER immich WITH PASSWORD '" + password.replace("'", "''") + "';")
P
TABLE="$(sql -c "select case when to_regclass('public.asset') is null then 'assets' else 'asset' end")"
COUNTS="select (select count(*) from $TABLE) || ' photos and videos, ' || (select count(*) from ${TABLE/asset/album}) || ' albums'"
BEFORE="$(sql -c "$COUNTS")"
echo "in the database: $BEFORE"

say "Starting Immich"
systemctl enable "$UNIT" japps-project@convertx.service
systemctl start "$UNIT"
wait_healthy immich-redis
wait_healthy immich-machine-learning
wait_healthy immich-server
AFTER="$(sql -c "$COUNTS")"
[[ "$BEFORE" = "$AFTER" ]] || die "the database held $BEFORE before the start and $AFTER now"
RUNS=yes
echo "running. You can already look at it: http://${APP_BIND:-127.0.0.1}:30041" # NOSONAR only shown, home network

say "Comparing every original with its checksum (10 to 30 minutes, Immich keeps running)"
sql -c "copy (select \"originalPath\", encode(checksum, 'hex') from $TABLE where not coalesce(\"isExternal\", false) order by 1) to stdout" \
    | nice -n 10 python3 -I "$HERE/check_photos.py" "$APP_DATA" "$HERE/photos-with-problems.txt"

say "DONE: Immich runs with $AFTER"
