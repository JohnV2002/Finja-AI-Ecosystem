#!/usr/bin/env bash
# Project: J. Apps - AI-Coding Tooling
# Module: AI-Coding/crypto-contract / infra/docker-vm/put-immich-key.sh
# Author: J. Apps (JohnV2002 / Sodakiller1)
# Version: 0.9.0
# Description: Runs on the trust VM. Stores the Immich key of finja-photos in OpenBao; it is typed or
#   pasted and never shown. The other values stay as they are.
# New in v0.9.0: First version.
# Copyright (c) 2026 J. Apps - Licensed under the MIT License.
set -euo pipefail
. /etc/profile.d/openbao.sh
read -rsp "Immich-Schluessel einfuegen und Enter druecken (wird nicht angezeigt): " KEY; echo
KEY=$(printf '%s' "$KEY" | tr -d '[:space:]')
[[ "$KEY" =~ ^[A-Za-z0-9_-]{30,100}$ ]] || { echo "Das sieht nicht nach einem Immich-Schluessel aus, nichts gespeichert." >&2; exit 1; }
printf '%s' "$KEY" | bao kv patch -mount=secret finja-photos/settings IMMICH_KEY=- >/dev/null
echo "Gespeichert."
