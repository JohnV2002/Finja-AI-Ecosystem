"""
Project: Finja - Twitch Interactivity Suite
Module: finja-chat / core/spotify_vault.py
Author: J. Apps (JohnV2002 / Sodakiller1)
Version: 2.7.0
Description: OpenBao KV v2 storage for the Spotify authorization and refreshed tokens.
New in v2.7.0: Project-scoped AppRole, verified TLS and versioned token writes.
Copyright (c) 2026 J. Apps - Licensed under the MIT License.
"""
from pathlib import Path
from threading import RLock
from urllib.parse import urlsplit

import requests
from spotipy.cache_handler import CacheHandler

from .exceptions import SpotifyNotConfiguredError, SpotifyTokenStoreError


class SpotifyVault(CacheHandler):
    project_path = "secret/data/finja-chat/settings"
    # github-contract: allow hardcoded_secret Public KV route, containing no credential. crypto-contract: allow CC-KEY-002 This is a KV route, not a token value.
    token_path = "secret/data/finja-chat/spotify"

    def __init__(self, directory):
        self.directory = Path(directory)
        self.lock = RLock()
        self.version = 0

    def _request(self, method, path, *, token=None, body=None, missing_ok=False):
        headers = {"X-Vault-Token": token} if token else {}
        try:
            address = (self.directory / "address").read_text().strip()
            parsed = urlsplit(address)
            if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.path not in ("", "/") or parsed.query or parsed.fragment:
                raise SpotifyTokenStoreError()
            with requests.Session() as session:
                session.trust_env = False
                response = session.request(method, f"{address.rstrip('/')}/v1/{path}",
                                           headers=headers, json=body, timeout=(3, 5),
                                           verify=str(self.directory / "ca.crt"), allow_redirects=False)
            if response.status_code == 404 and missing_ok:
                return {}
            if not 200 <= response.status_code < 300:
                raise SpotifyTokenStoreError()
            return response.json() if response.content else {}
        except (OSError, ValueError):  # requests' own errors are OSErrors
            raise SpotifyTokenStoreError() from None

    def _access(self, method, path, **options):
        try:
            credentials = {name: (self.directory / name).read_text().strip()
                           for name in ("role_id", "secret_id")}
            login = self._request("POST", "auth/approle/login", body=credentials)
            token = login["auth"]["client_token"]
        except (OSError, KeyError, TypeError):
            raise SpotifyTokenStoreError() from None
        return self._request(method, path, token=token, **options)

    def settings(self):
        # No mount at all is a local run without OpenBao. A mount that cannot be read is a fault.
        if not self.directory.is_dir():
            return {}
        return self._access("GET", self.project_path)["data"]["data"]

    def load_record(self):
        """The stored token record (empty before the first authorization); remembers its version."""
        with self.lock:
            record = self._access("GET", self.token_path, missing_ok=True).get("data") or {}
            self.version = (record.get("metadata") or {}).get("version", 0)
            return record.get("data") or {}

    def get_cached_token(self):
        with self.lock:
            token = self.load_record().get("token")
            if not isinstance(token, dict) or not token.get("refresh_token"):
                raise SpotifyNotConfiguredError("Spotify authorization is missing in OpenBao")
            return token

    def save_token_to_cache(self, token_info):
        with self.lock:
            result = self._access("POST", self.token_path,
                                  body={"options": {"cas": self.version}, "data": {"token": token_info}})
            self.version = result["data"]["version"]
