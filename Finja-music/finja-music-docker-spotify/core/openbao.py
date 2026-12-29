"""
Project: Finja - Twitch Interactivity Suite
Module: finja-music-docker-spotify / core/openbao.py
Author: J. Apps (JohnV2002 / Sodakiller1)
Version: 1.7.0
Description: The music service's own access to OpenBao (KV v2): it reads its settings and reads
    and renews its Spotify login. Nothing is written to a file or an environment variable.
New in 1.5.0: First version (own AppRole, pinned CA, versioned writes).
Copyright (c) 2026 J. Apps - Licensed under the MIT License.
"""
from __future__ import annotations

from pathlib import Path
from threading import RLock
from typing import Any, Optional
from urllib.parse import urlsplit

import requests

from .exceptions import MusicTokenStoreError


class MusicVault:
    settings_path = "secret/data/finja-musik-api/settings"
    login_path = "secret/data/finja-musik-api/spotify"

    def __init__(self, directory: str | Path) -> None:
        self.directory = Path(directory)
        self.lock = RLock()
        self.version = 0
        self._unsaved = ""

    def _address(self) -> str:
        address = (self.directory / "address").read_text(encoding="utf-8").strip()
        parts = urlsplit(address)
        extras = parts.username or parts.password or parts.query or parts.fragment
        if parts.scheme != "https" or not parts.hostname or extras or parts.path not in ("", "/"):
            raise MusicTokenStoreError()
        return address.rstrip("/")

    def _request(self, method: str, path: str, *, access: str = "", body: Optional[dict] = None,
                 missing_ok: bool = False) -> dict[str, Any]:
        headers = {"X-Vault-Token": access} if access else {}
        try:
            with requests.Session() as session:
                session.trust_env = False
                response = session.request(method, f"{self._address()}/v1/{path}", headers=headers, json=body,
                                           timeout=(3, 5), verify=str(self.directory / "ca.crt"),
                                           allow_redirects=False)
            if response.status_code == 404 and missing_ok:
                return {}
            if not 200 <= response.status_code < 300:
                raise MusicTokenStoreError(status_code=response.status_code)
            return response.json() if response.content else {}
        except (OSError, ValueError):  # requests' own errors are OSErrors; their text can hold the address
            raise MusicTokenStoreError() from None

    def _access(self, method: str, path: str, **options: Any) -> dict[str, Any]:
        try:
            role = {name: (self.directory / name).read_text(encoding="utf-8").strip()
                    for name in ("role_id", "secret_id")}
            access = self._request("POST", "auth/approle/login", body=role)["auth"]["client_token"]
        except (OSError, KeyError, TypeError):
            raise MusicTokenStoreError() from None
        return self._request(method, path, access=access, **options)

    def settings(self) -> dict[str, str]:
        # No mount at all is a local run without OpenBao. A mount that cannot be read is a fault.
        if not self.directory.is_dir():
            return {}
        return self._access("GET", self.settings_path)["data"]["data"]

    def load_login(self) -> str:
        """The stored Spotify refresh token, or "" before the first login; remembers its version."""
        with self.lock:
            record = self._access("GET", self.login_path, missing_ok=True).get("data") or {}
            version = (record.get("metadata") or {}).get("version", 0)
            if self._unsaved and version == self.version:
                renewed = self._unsaved
                self.save_login(renewed)  # Spotify's last renewal could not be stored then
                return renewed
            self._unsaved, self.version = "", version
            return (record.get("data") or {}).get("refresh_token", "")

    def save_login(self, refresh_token: str) -> None:
        """Replace the login, but only the version that was read: a newer login is never overwritten."""
        with self.lock:
            self._unsaved = refresh_token
            result = self._access("POST", self.login_path, body={
                "options": {"cas": self.version}, "data": {"refresh_token": refresh_token}})
            self._unsaved, self.version = "", result["data"]["version"]
