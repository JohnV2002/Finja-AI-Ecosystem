"""
======================================================================
         Finja Weather API – Smoke Test
======================================================================

  Project: Finja - Twitch Interactivity Suite
  Module:  finja-weather / test_weather
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 1.3.0

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License

  Made with ❤️ by Sodakiller1 (J. Apps / JohnV2002)
  Website: https://jappshome.de
  Support: https://buymeacoffee.com/J.Apps

----------------------------------------------------------------------
 Description:
----------------------------------------------------------------------
  Smoke test for a running Finja Weather API, not a pytest suite.

  Usage:
      python test_weather.py [base_url]
  Default: http://localhost:8095. The key of the calling service comes from the
  environment variable JCOMM_KEY_FINJA_NERVEN_ZENTRALE_V3.

 New in v1.3.0: signed requests.
======================================================================
"""

import json
import sys

import requests

from jcomm import env_keys, sign_request

CALLER = "finja-nerven-zentrale-v3"
# Leipzig, DE as a sample place.
PLACE = {"latitude": 51.34, "longitude": 12.37}


def ask(base: str, method: str, path: str, body: dict | None = None) -> requests.Response:
    data = json.dumps(body).encode() if body else b""
    headers = sign_request(method, path, data, key_id=CALLER, key=env_keys()[CALLER])
    return requests.request(method, base + path, data=data, headers=headers, timeout=20)


def main() -> None:
    """Run health, current, forecast and statistics once."""
    base = (sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8095").rstrip("/")
    print("health  :", requests.get(f"{base}/health", timeout=8).json())
    current = ask(base, "POST", "/current", PLACE)
    print("current :", current.status_code, current.json())
    forecast = ask(base, "POST", "/forecast", {**PLACE, "days": 3})
    print("forecast:", forecast.status_code, "days =", len(forecast.json().get("days", [])))
    print("stats   :", ask(base, "GET", "/stats").json())


if __name__ == "__main__":
    main()
