#!/usr/bin/env bash
# Project: J. Apps - AI-Coding Tooling
# Module: AI-Coding/crypto-contract / infra/docker-vm/add-projects.sh
# Author: J. Apps (JohnV2002 / Sodakiller1)
# Version: 0.9.0
# Description: Registers staged projects on the workload VM (run with sudo). The folder next to this
#   script holds <project>.conf and, for projects with secrets, <project>/role_id and secret_id.
#   Nothing that exists is overwritten. Projects named as arguments are also enabled and started.
# New in v0.9.0: First version.
# Copyright (c) 2026 J. Apps - Licensed under the MIT License.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
CONF="${CONF:-/etc/japps/projects}"; ROLES="${ROLES:-/etc/japps/approle}"
[ "$(id -u)" = 0 ] || { echo "Please run with sudo." >&2; exit 2; }
for file in "$HERE"/*.conf; do
    project="$(basename "$file" .conf)"
    case "$project" in *[!a-z0-9-]*|"") echo "invalid project name" >&2; exit 2 ;; esac
    [ ! -e "$CONF/$project.conf" ] || { echo "$project is already registered, nothing changed there"; continue; }
    if [ -d "$HERE/$project" ]; then
        install -d -m 0700 -o root -g root "$ROLES/$project"
        for part in role_id secret_id; do
            [ -s "$HERE/$project/$part" ] || { echo "$project: $part is missing" >&2; exit 1; }
            install -m 0600 -o root -g root "$HERE/$project/$part" "$ROLES/$project/$part"
            shred -u "$HERE/$project/$part"
        done
    fi
    install -m 0600 -o root -g root "$file" "$CONF/$project.conf"
    echo "$project registered"
done
for project in "$@"; do
    [ -e "$CONF/$project.conf" ] || { echo "$project is not registered" >&2; exit 1; }
    echo "==> Starting $project (building takes a few minutes the first time)"
    systemctl enable --now "japps-project@$project.service"
    /usr/local/sbin/japps-status "$project"
done
echo "DONE"
