#!/usr/bin/env bash
# ============================================================================
# Project: J. Apps - AI-Coding Tooling
# Module: AI-Coding/crypto-contract / infra/docker-vm/immich/update.sh
# Author: J. Apps (JohnV2002 / Sodakiller1)
# Version: 0.9.0
# Description: Moves Immich to the images in the new project.conf.example. A newer Immich changes the
#   database for good, so: copy the database, try the new version on the copy (photos read-only),
#   compare, switch, compare again. Any failure brings the old version and its database back.
#   Photos and databases are only ever copied or renamed, never deleted.
# New in v0.9.0: first version (1.141.1 to 4.0.1).
# Copyright (c) 2026 J. Apps - Licensed under the MIT License.
# ============================================================================
#
# Usage on the workload VM, from the folder with the new files: sudo bash update.sh
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONF="${CONF:-/etc/japps/projects/immich.conf}"
SECRETS="${SECRETS:-/run/japps/immich/.env}"
WAIT_STEPS="${WAIT_STEPS:-300}"
OWNER="${OWNER:-100000}" # root of the containers (userns-remap)
UNIT="japps-project@immich.service"
STAMP="$(date +%Y%m%d-%H%M%S)"
STATE=untouched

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
: "${DIR:?missing in the settings}" "${APP_DATA:?missing in the settings}"
DATABASE="$APP_DATA/postgres"
[[ -f "$DATABASE/PG_VERSION" ]] || die "the database folder is missing"
FIRST="$APP_DATA/postgres-backup-${STAMP}-first"
BACKUP="$APP_DATA/postgres-backup-${STAMP}"
TRIAL="$APP_DATA/postgres-trial-${STAMP}"
OLD_CONF="${CONF}.before-${STAMP}"
OLD_COMPOSE="$DIR/docker-compose.yml.before-${STAMP}"
NOTES="$(mktemp -d)" # lists of what is in the database, root only
mapfile -t PINS < <(grep -E '^[A-Z_]+_IMAGE=' "$HERE/project.conf.example")
[[ "${#PINS[@]}" = 4 ]] || die "project.conf.example has to name four images"

trial() { (cd "$HERE" && env "${PINS[@]}" TRIAL_DB="$TRIAL" docker compose -p immich-trial -f docker-compose.yml -f docker-compose.trial.yml --env-file "$SECRETS" "$@"); }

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
    docker logs --tail 25 "$container" >&2 || true
    return 1
}

# One line per photo, album, photo in an album and user. The join table's columns were renamed on the way.
inventory() {
    local container="$1"
    docker exec -i "$container" psql -X -q -v ON_ERROR_STOP=1 -U immich -d immich -At <<'Q' | LC_ALL=C sort
select 'photo ' || "originalPath" || ' ' || encode(checksum, 'hex') from asset;
select 'album ' || id || ' ' || "albumName" from album;
select 'user ' || id from "user";
select 'in album ' || (select string_agg(value, ' ' order by key) from json_each_text(row_to_json(entry)) where key like 'a%Id') from album_asset entry;
Q
}

# Everything from the first list has to be in the second; new uploads in between are fine.
compare() {
    local before="$1" after="$2" kind missing
    for kind in photo album "in album" user; do
        missing="$(LC_ALL=C comm -23 "$before" "$after" | grep -c "^$kind " || true)"
        echo "  $kind: $(grep -c "^$kind " "$before" || true) before, $missing missing"
    done
    grep -q '^photo ' "$before" || die "the old database names no photos, that cannot be right"
    [[ -z "$(LC_ALL=C comm -23 "$before" "$after")" ]] || die "something is missing in the new version"
    echo "OK: nothing is missing"
}

# Whatever goes wrong: the old version runs again with its old database.
finish() {
    local code=$?
    trap - EXIT
    set +e
    trial down --remove-orphans >/dev/null 2>&1
    rm -rf -- "${TRIAL:?}" "${NOTES:?}"
    case "$STATE" in
        stopped)
            systemctl start "$UNIT" ;;
        switched)
            say "Going back to the old version"
            systemctl stop "$UNIT"
            mv "$DATABASE" "$APP_DATA/postgres-failed-${STAMP}" && cp -a "$BACKUP" "$DATABASE"
            cat "$OLD_CONF" > "$CONF"
            cat "$OLD_COMPOSE" > "$DIR/docker-compose.yml"
            systemctl start "$UNIT"
            wait_healthy immich-server && echo "The old version runs again, nothing is lost." ;;
        *) ;; # nothing was changed, or everything worked
    esac
    [[ "$code" = 0 || "$STATE" = done ]] || echo "Immich was NOT updated. Backups: $APP_DATA/postgres-backup-${STAMP}*" >&2
    exit "$code"
}
trap finish EXIT

NEW="$(printf '%s\n' "${PINS[@]}" | sed -n 's/^IMMICH_SERVER_IMAGE=\(.*\)@.*/\1/p')"
say "New image: $NEW"
[[ "${IMMICH_SERVER_IMAGE:-}" != "$NEW@"* ]] || die "this version is already installed"
[[ "$(df -Pk "$APP_DATA" | awk 'NR == 2 {print $4}')" -gt "$(($(du -sk "$DATABASE" | cut -f1) * 5))" ]] || die "not enough free space"
japps-secrets immich
wait_healthy immich-server
trial pull --quiet postgres redis server
env "${PINS[@]}" docker compose -p immich-pull -f "$HERE/docker-compose.yml" --env-file "$SECRETS" pull --quiet machine-learning

say "Copying the database (Immich pauses for a moment)"
inventory immich-postgres > "$NOTES/first"
STATE=stopped
systemctl stop "$UNIT"
cp -a "$DATABASE" "$FIRST"
systemctl start "$UNIT"
STATE=untouched

say "Trial on the copy: photos read-only, no network"
cp -a "$FIRST" "$TRIAL"
trial up -d server
wait_healthy immich-trial-server
inventory immich-trial-postgres > "$NOTES/trial"
compare "$NOTES/first" "$NOTES/trial"
trial down --remove-orphans

say "Switching"
wait_healthy immich-server
inventory immich-postgres > "$NOTES/before"
STATE=stopped
systemctl stop "$UNIT"
cp -a "$DATABASE" "$BACKUP" # again: a phone may have uploaded something since the first copy
cat "$CONF" > "$OLD_CONF"
cat "$DIR/docker-compose.yml" > "$OLD_COMPOSE"
install -d -m 0750 -o "$OWNER" -g "$OWNER" "$APP_DATA/cache"
STATE=switched
{ grep -vE '^[A-Z_]+_IMAGE=' "$OLD_CONF"; printf '%s\n' "${PINS[@]}"; } > "$CONF"
cat "$HERE/docker-compose.yml" > "$DIR/docker-compose.yml"
systemctl start "$UNIT"
wait_healthy immich-server
wait_healthy immich-machine-learning
inventory immich-postgres > "$NOTES/after"
compare "$NOTES/before" "$NOTES/after"
STATE=done
echo "Immich runs with $NEW. You can already use it."

say "Comparing every original with its checksum (about 10 minutes, Immich keeps running)"
sed -n 's/^photo \(.*\) \([0-9a-f]\{40\}\)$/\1\t\2/p' "$NOTES/before" | nice -n 10 python3 -I "$HERE/check_photos.py" "$APP_DATA" "$HERE/photos-with-problems.txt"

say "DONE: $NEW, nothing is missing"
echo "Backups of the old database (delete them when you are happy): $BACKUP and $FIRST"
