"""
Project: Finja - Twitch Interactivity Suite
Module: finja-chat / test_spotify_vault.py
Author: J. Apps (JohnV2002 / Sodakiller1)
Version: 2.7.1
Description: Settings and Spotify token in OpenBao: what is read, written, refused and reported.
New in v2.7.0: First version.
Copyright (c) 2026 J. Apps - Licensed under the MIT License.
"""
import json
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
import requests

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import authorize_spotify
from core.exceptions import SpotifyNotConfiguredError, SpotifyTokenStoreError
from core.spotify_vault import SpotifyVault

ADDRESS = "https://bao.example.invalid:8200"
TOKEN = {"access_token": "a", "refresh_token": "r", "expires_at": 1}


class FakeBao:
    """Answers like OpenBao's AppRole login and KV v2, including check-and-set."""

    def __init__(self, monkeypatch):
        self.records, self.calls, self.status = {}, [], None
        monkeypatch.setattr(requests.Session, "request", self.request)

    def request(self, method, url, headers=None, json=None, **options):
        self.calls.append((method, url, dict(headers or {}), options))
        path = url.removeprefix(ADDRESS + "/v1/")
        if self.status:
            return self.answer(self.status, {})
        if path == "auth/approle/login":
            assert json == {"role_id": "role", "secret_id": "secret"}
            return self.answer(200, {"auth": {"client_token": "short-lived"}})
        assert headers == {"X-Vault-Token": "short-lived"}
        version, data = self.records.get(path, (0, None))
        if method == "GET":
            return self.answer(200, {"data": {"data": data, "metadata": {"version": version}}}) if data else self.answer(404, {})
        if json["options"]["cas"] != version:
            return self.answer(400, {})
        self.records[path] = (version + 1, json["data"])
        return self.answer(200, {"data": {"version": version + 1}})

    @staticmethod
    def answer(status, body):
        response = requests.Response()
        response.status_code, response._content = status, json.dumps(body).encode()
        return response


@pytest.fixture
def mount(tmp_path):
    for name, value in {"address": ADDRESS, "role_id": "role", "secret_id": "secret", "ca.crt": "ca"}.items():
        (tmp_path / name).write_text(value + "\n")
    return tmp_path


@pytest.fixture
def bao(monkeypatch):
    return FakeBao(monkeypatch)


def test_a_local_run_without_openbao_has_no_settings(tmp_path, bao):
    assert SpotifyVault(tmp_path / "missing").settings() == {}
    assert bao.calls == []


def test_a_mount_that_cannot_be_read_is_reported_instead_of_ignored(tmp_path, bao):
    vault = SpotifyVault(tmp_path)
    with pytest.raises(SpotifyTokenStoreError) as caught:
        vault.settings()
    assert caught.value.code == "FINJA-541"


def test_settings_are_read_with_the_pinned_ca_and_without_redirects(mount, bao):
    bao.records[SpotifyVault.project_path] = (1, {"SR_MODERATED": "true"})
    assert SpotifyVault(mount).settings() == {"SR_MODERATED": "true"}
    for _, _, _, options in bao.calls:
        assert options["verify"] == str(mount / "ca.crt")
        assert options["allow_redirects"] is False


@pytest.mark.parametrize("address", ["http://bao.example.invalid:8200", "https://user:pw@bao.example.invalid",
                                     "https://bao.example.invalid/path", "https://"])
def test_only_a_plain_https_address_is_used(mount, bao, address):
    (mount / "address").write_text(address)
    vault = SpotifyVault(mount)
    with pytest.raises(SpotifyTokenStoreError):
        vault.settings()
    assert bao.calls == []


def test_a_missing_token_asks_for_the_authorization(mount, bao):
    vault = SpotifyVault(mount)
    with pytest.raises(SpotifyNotConfiguredError) as caught:
        vault.get_cached_token()
    assert caught.value.code == "FINJA-103"


def test_a_refreshed_token_replaces_only_the_version_it_was_read_from(mount, bao):
    first, second = SpotifyVault(mount), SpotifyVault(mount)
    first.save_token_to_cache(TOKEN)
    # crypto-contract: allow CC-CMP-001 Compares a made-up token in a test.
    assert second.get_cached_token() == TOKEN
    second.save_token_to_cache({**TOKEN, "access_token": "b"})
    with pytest.raises(SpotifyTokenStoreError):
        first.save_token_to_cache({**TOKEN, "access_token": "old"})
    assert first.get_cached_token()["access_token"] == "b"


def test_a_refusal_never_repeats_what_openbao_said(mount, bao):
    bao.status = 403
    vault = SpotifyVault(mount)
    with pytest.raises(SpotifyTokenStoreError) as caught:
        vault.get_cached_token()
    assert str(caught.value) == "Spotify token storage in OpenBao failed."
    assert caught.value.__cause__ is None


class FakeAuth:
    def __init__(self, vault):
        self.vault, self.codes = vault, []

    def get_authorize_url(self, state):
        return "https://accounts.spotify.com/authorize?state=" + state

    def get_access_token(self, code, as_dict, check_cache):
        self.codes.append(code)
        self.vault.save_token_to_cache(TOKEN)


@pytest.fixture
def login(mount, bao, monkeypatch):
    vault = SpotifyVault(mount)
    auth = FakeAuth(vault)
    monkeypatch.setattr(authorize_spotify.server, "vault", vault)
    monkeypatch.setattr(authorize_spotify.server, "sp", type("Client", (), {"auth_manager": auth})())
    return auth


def test_the_login_stores_the_token_and_shows_no_secret(login, bao, capsys):
    def paste(_prompt):
        state = parse_qs(urlsplit(capsys.readouterr().out.split()[-1]).query)["state"][0]
        return f"https://127.0.0.1:8080/callback?code=one-time&state={state}"

    authorize_spotify.authorize(ask=paste)
    assert login.codes == ["one-time"]
    assert bao.records[SpotifyVault.token_path] == (1, {"token": TOKEN})
    assert "one-time" not in "".join(capsys.readouterr())


@pytest.mark.parametrize("answer", ["https://127.0.0.1:8080/callback?code=stolen&state=other",
                                    "https://127.0.0.1:8080/callback?code=stolen",
                                    "https://127.0.0.1:8080/callback?error=access_denied", ""])
def test_an_answer_from_another_login_is_refused(login, answer):
    with pytest.raises(SpotifyNotConfiguredError):
        authorize_spotify.authorize(ask=lambda _prompt: answer)
    assert login.codes == []
