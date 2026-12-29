#!/usr/bin/env bash
# ======================================================================
#          Finja YouTube Shorts – Entrypoint
# ======================================================================
#
#   Project: Finja - Twitch Interactivity Suite
#   Module:  finja-youtube
#   Author:  J. Apps (JohnV2002 / Sodakiller1)
#   Version: 2.0.0
#
#   Description: Starts Chromium in the phone layout,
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
    --user-agent="Mozilla/5.0 (Linux; Android 13; SM-S908B) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36" \
    --window-size=412,915 --hide-scrollbars \
    --disable-background-networking --disable-sync --disable-translate --disable-extensions \
    --disk-cache-size=67108864 --user-data-dir=/tmp/profile about:blank &

uvicorn youtube_api:app --host 0.0.0.0 --port 8060 --no-access-log &

trap 'kill $(jobs -p) 2>/dev/null; wait' TERM INT
wait -n || true
echo "Chromium or the service has ended, stopping the container" >&2
kill $(jobs -p) 2>/dev/null || true
exit 1
