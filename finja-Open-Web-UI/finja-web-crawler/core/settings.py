"""
Project: Finja - Twitch Interactivity Suite
Module: finja-web-crawler / core/settings.py
Author: J. Apps (JohnV2002 / Sodakiller1)
Version: 3.0.0
Description: The web crawler's settings from its own OpenBao record (KV v2, read only), kept in
    process memory. Nothing is written to a file or an environment variable.
New in v3.0.0: First version (own AppRole, pinned CA).
Copyright (c) 2026 J. Apps - Licensed under the MIT License.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import requests

from .exceptions import CrawlerSettingsError

RECORD = "secret/data/finja-web-crawler/settings"


def _request(directory: Path, method: str, path: str, **options: Any) -> dict[str, Any]:
    address = (directory / "address").read_text(encoding="utf-8").strip()
    parts = urlsplit(address)
    extras = parts.username or parts.password or parts.query or parts.fragment
    if parts.scheme != "https" or not parts.hostname or extras or parts.path not in ("", "/"):
        raise CrawlerSettingsError()
    with requests.Session() as session:
        session.trust_env = False
        # The address is no user input: the operator mounts it read-only, it has to be https and the
        # server has to show a certificate of the mounted CA.
        response = session.request(method, f"{address.rstrip('/')}/v1/{path}", timeout=(3, 5),  # NOSONAR
                                   verify=str(directory / "ca.crt"), allow_redirects=False, **options)
    if response.status_code != 200:
        raise CrawlerSettingsError(status_code=response.status_code)
    return response.json()


def load(directory: str | Path) -> dict[str, str]:
    """The settings record. No mount at all is a local run; a mount that cannot be read is a fault."""
    directory = Path(directory)
    if not directory.is_dir():
        return {}
    try:
        role = {name: (directory / name).read_text(encoding="utf-8").strip() for name in ("role_id", "secret_id")}
        access = _request(directory, "POST", "auth/approle/login", json=role)["auth"]["client_token"]
        return _request(directory, "GET", RECORD, headers={"X-Vault-Token": access})["data"]["data"]
    except (OSError, ValueError, KeyError, TypeError):  # requests' own errors are OSErrors
        raise CrawlerSettingsError() from None


settings = load(os.getenv("FINJA_WEB_CRAWLER_BAO_DIR", "/run/secrets/finja-web-crawler"))


def option(name: str, default: str = "") -> str:
    """One setting: from OpenBao, for local runs from the process environment."""
    return str(settings.get(name) or os.getenv(name) or default).strip()
