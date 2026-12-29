#!/usr/bin/env bash
# ============================================================================
# Project: J. Apps - AI-Coding Tooling
# Module: AI-Coding/crypto-contract / infra/docker-vm/homebox/update.sh
# Author: J. Apps (JohnV2002 / Sodakiller1)
# Version: 0.9.0
# Description: Moves Homebox to the image in the new docker-compose.yml. The database of a newer
#   Homebox cannot go back, so: back up, try the new version on a copy, compare everything,
#   switch, compare again. Any failure brings the old version back with its old data.
#   The data folder is only ever copied or renamed, never deleted.
# New in v0.9.0: first version (0.21.0 to 0.27.1).
# Copyright (c) 2026 J. Apps - Licensed under the MIT License.
# ============================================================================
#
# Usage on the workload VM, from the folder with the new files: sudo bash update.sh
# role_id and secret_id in this folder (optional) are the project's new OpenBao access; they are
# moved to their root-only place.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONF="${CONF:-/etc/japps/projects/homebox.conf}"
CRED="${CRED:-/etc/japps/approle/homebox}"
SECRETS="${SECRETS:-/run/japps/homebox/.env}"
WAIT_STEPS="${WAIT_STEPS:-90}"
UNIT="japps-project@homebox.service"
STAMP="$(date +%Y%m%d-%H%M%S)"

say() { printf '\n==> %s\n' "$*"; }
die() { printf 'FAILED: %s\n' "$*" >&2; exit 1; }
setting() {
    local name="$1"
    sed -n "s/^${name}=//p" "$CONF" | tail -n 1 | sed -e 's/^"\(.*\)"$/\1/' -e "s/^'\(.*\)'\$/\1/"
}

[[ "$(id -u)" = 0 ]] || die "run it with sudo"
[[ -r "$CONF" ]] || die "$CONF is missing"
DIR="$(setting DIR)"
DATA="$(setting HOMEBOX_DATA)"
DATA="${DATA%/}"
case "$DATA" in /*/*) ;; *) die "HOMEBOX_DATA is no usable folder" ;; esac
[[ -f "$DIR/docker-compose.yml" ]] || die "no docker-compose.yml in the project folder"
[[ -f "$DATA/homebox.db" ]] || die "no homebox.db in the data folder"
FIRST="${DATA}-backup-${STAMP}-first"
BACKUP="${DATA}-backup-${STAMP}"
TRIAL="${DATA}-trial-${STAMP}"
OLD_COMPOSE="$DIR/docker-compose.yml.before-${STAMP}"
STATE=untouched

trial() { HOMEBOX_DATA="$TRIAL" HOMEBOX_BIND=127.0.0.1 docker compose -p homebox-trial -f "$HERE/docker-compose.yml" -f "$HERE/docker-compose.trial.yml" "$@"; }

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
    docker logs --tail 15 "$container" >&2 || true
    return 1
}

# Whatever goes wrong: the old version runs again with its old data.
finish() {
    local code=$?
    trap - EXIT
    set +e
    trial down --remove-orphans >/dev/null 2>&1
    rm -rf -- "${TRIAL:?}"
    case "$STATE" in
        stopped)
            systemctl start "$UNIT" ;;
        switched)
            say "Going back to the old version"
            systemctl stop "$UNIT"
            mv "$DATA" "${DATA}-failed-${STAMP}" && cp -a "$BACKUP" "$DATA" && cat "$OLD_COMPOSE" > "$DIR/docker-compose.yml"
            systemctl start "$UNIT"
            wait_healthy homebox && echo "The old version runs again, nothing is lost." ;;
        *) ;; # nothing was changed, or everything worked
    esac
    [[ "$code" = 0 ]] || echo "Homebox was NOT updated. Backups: ${DATA}-backup-${STAMP}*" >&2
    exit "$code"
}
trap finish EXIT

NEW="$(sed -n 's/^ *image: *//p' "$HERE/docker-compose.yml")"
say "New image: ${NEW%@*}"
cmp -s "$HERE/docker-compose.yml" "$DIR/docker-compose.yml" && die "this version is already installed"
NEED=$(($(du -sk "$DATA" | cut -f1) * 4))
[[ "$(df -Pk "$DATA" | awk 'NR == 2 {print $4}')" -gt "$NEED" ]] || die "not enough free space for backup and trial"

if [[ -f "$HERE/role_id" ]] && [[ -f "$HERE/secret_id" ]]; then
    say "Installing the OpenBao access"
    install -d -m 0700 "$CRED"
    for name in role_id secret_id; do
        install -m 0600 "$HERE/$name" "$CRED/$name"
        rm -f -- "${HERE:?}/${name:?}"
    done
fi
japps-secrets homebox
grep -q '^HBOX_AUTH_API_KEY_PEPPER=.\{32,\}' "$SECRETS" || die "HBOX_AUTH_API_KEY_PEPPER is missing in OpenBao"
trial pull --quiet

say "Backup (Homebox pauses for a moment)"
STATE=stopped
systemctl stop "$UNIT"
cp -a "$DATA" "$FIRST"
systemctl start "$UNIT"
STATE=untouched

say "Trial on a copy, without network"
cp -a "$FIRST" "$TRIAL"
trial up -d
wait_healthy homebox-trial
trial stop
python3 -I "$HERE/check_data.py" "$FIRST" "$TRIAL"

say "Switching"
STATE=stopped
systemctl stop "$UNIT"
cp -a "$DATA" "$BACKUP" # again: somebody may have changed something since the first copy
cat "$DIR/docker-compose.yml" > "$OLD_COMPOSE"
STATE=switched
cat "$HERE/docker-compose.yml" > "$DIR/docker-compose.yml"
systemctl start "$UNIT"
wait_healthy homebox
python3 -I "$HERE/check_data.py" "$BACKUP" "$DATA"
STATE=done

say "DONE: Homebox runs ${NEW%@*}, nothing is missing"
echo "Backups of the old version (delete them when you are happy): $BACKUP and $FIRST"
