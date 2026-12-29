#!/usr/bin/env bash
# ======================================================================
#          Finja Instagram Reels – Entrypoint
# ======================================================================
#
#   Project: Finja - Twitch Interactivity Suite
#   Module:  finja-instagram
#   Author:  J. Apps (JohnV2002 / Sodakiller1)
#   Version: 2.0.0
#
#   Description: Starts Chromium in the desktop layout,
#   because the arrow keys only move the Reels there,
#   then the service. When one of them ends, the container ends, and
#   Docker starts both again.
#
#   New in v2.0.0: Chromium gets none of the service's keys and cookies in
#   its environment, no website may talk to its control port, and the
#   container no longer asks a foreign service for its address.
#
#   Copyright (c) 2026 J. Apps – Licensed under the MIT License.
# ======================================================================

set -euo pipefail

env -i PATH="$PATH" HOME=/tmp TZ="${TZ:-UTC}" chromium \
    --headless=new --no-sandbox --disable-dev-shm-usage --disable-gpu \
    --remote-debugging-address=127.0.0.1 --remote-debugging-port=9222 \
    --no-first-run --no-default-browser-check \
    --window-size=1920,1080 \
    --disable-background-networking --disable-sync --disable-translate --disable-extensions \
    --disk-cache-size=67108864 --user-data-dir=/tmp/profile about:blank &

uvicorn instagram_api:app --host 0.0.0.0 --port 8061 --no-access-log &

trap 'kill $(jobs -p) 2>/dev/null; wait' TERM INT
wait -n || true
echo "Chromium or the service has ended, stopping the container" >&2
kill $(jobs -p) 2>/dev/null || true
exit 1
