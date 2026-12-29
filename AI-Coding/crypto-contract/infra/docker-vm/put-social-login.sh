#!/usr/bin/env bash
# Project: J. Apps - AI-Coding Tooling
# Module: AI-Coding/crypto-contract / infra/docker-vm/put-social-login.sh
# Author: J. Apps (JohnV2002 / Sodakiller1)
# Version: 0.9.0
# Description: Runs on the trust VM. Stores the VPN login (typed, not shown) or a cookie export (from
#   standard input) for finja-youtube or finja-instagram in OpenBao; the other values stay as they are.
#     put-social-login finja-youtube vpn
#     put-social-login finja-youtube cookies < cookies.json
# New in v0.9.0: First version.
# Copyright (c) 2026 J. Apps - Licensed under the MIT License.
set -euo pipefail
SERVICE="${1:-}"; WHAT="${2:-}"
case "$SERVICE" in finja-youtube|finja-instagram) ;; *) echo "usage: put-social-login finja-youtube|finja-instagram vpn|cookies" >&2; exit 2 ;; esac
. /etc/profile.d/openbao.sh
case "$WHAT" in
    vpn)
        read -rsp "OpenVPN name (not shown): " NAME; echo
        read -rsp "OpenVPN password (not shown): " WORD; echo
        [[ "$NAME" =~ ^[A-Za-z0-9+_-]{8,}$ && "$WORD" =~ ^[A-Za-z0-9+_-]{8,}$ ]] || { echo "This does not look like an OpenVPN login, nothing stored."; exit 1; }
        VALUES=$(printf '{"OPENVPN_USER":"%s","OPENVPN_PASSWORD":"%s"}' "$NAME" "$WORD") ;;
    cookies)
        VALUES=$(python3 -c '
import base64, json, sys
cookies = json.load(sys.stdin)
if not isinstance(cookies, list) or not all({"name", "value", "domain"} <= set(one) for one in cookies):
    sys.exit("This is no cookie export in JSON, nothing stored.")
print(json.dumps({"COOKIES_B64": base64.b64encode(json.dumps(cookies).encode()).decode()}))') ;;
    *) echo "vpn or cookies?" >&2; exit 2 ;;
esac
printf '%s' "$VALUES" | bao kv patch -mount=secret "projects/$SERVICE" - >/dev/null
echo "Stored: $WHAT for $SERVICE."
