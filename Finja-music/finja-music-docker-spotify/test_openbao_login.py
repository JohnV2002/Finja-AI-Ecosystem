"""
Project: Finja - Twitch Interactivity Suite
Module: finja-music-docker-spotify / test_openbao_login.py
Author: J. Apps (JohnV2002 / Sodakiller1)
Version: 1.5.0
Description: Settings and Spotify login in OpenBao, and linking an account: what is read, written,
    refused and never shown.
New in 1.5.0: First version.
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
from core.exceptions import MusicTokenStoreError, SpotifyReauthorizationRequiredError
from core.openbao import MusicVault

ADDRESS = "https://bao.example.invalid:8200"
SETTINGS = {"SPOTIFY_CLIENT_ID": "app", "SPOTIFY_CLIENT_SECRET": "app-secret",
            "SPOTIFY_REDIRECT_URI": "https://127.0.0.1:8080/callback"}


def answer(status: int, body: dict) -> requests.Response:
    response = requests.Response()
    response.status_code, response._content = status, json.dumps(body).encode()
    return response


class FakeBao:
    """Answers like OpenBao's AppRole login and KV v2, including check-and-set."""

    def __init__(self, monkeypatch):
        self.records, self.calls, self.down = {}, [], False
        monkeypatch.setattr(requests.Session, "request", self.request)

    def request(self, method, url, headers=None, json=None, **options):
        self.calls.append(options)
        path = url.removeprefix(ADDRESS + "/v1/")
        if self.down:
            return answer(503, {"errors": ["sealed"]})
        if path == "auth/approle/login":
            assert json == {"role_id": "role", "secret_id": "secret"}
            return answer(200, {"auth": {"client_token": "short-lived"}})
        assert headers == {"X-Vault-Token": "short-lived"}
        version, data = self.records.get(path, (0, None))
        if method == "GET":
            return answer(200, {"data": {"data": data, "metadata": {"version": version}}}) if data else answer(404, {})
        if json["options"]["cas"] != version:
            return answer(400, {})
        self.records[path] = (version + 1, json["data"])
        return answer(200, {"data": {"version": version + 1}})


@pytest.fixture
def mount(tmp_path):
    for name, value in {"address": ADDRESS, "role_id": "role", "secret_id": "secret", "ca.crt": "ca"}.items():
        (tmp_path / name).write_text(value + "\n", encoding="utf-8")
    return tmp_path


@pytest.fixture
def bao(monkeypatch):
    fake = FakeBao(monkeypatch)
    fake.records[MusicVault.settings_path] = (1, SETTINGS)
    return fake


def test_a_local_run_without_openbao_has_no_settings(tmp_path, bao):
    assert MusicVault(tmp_path / "missing").settings() == {}
    assert bao.calls == []


def test_a_mount_that_cannot_be_read_is_reported_instead_of_ignored(tmp_path, bao):
    vault = MusicVault(tmp_path)
    with pytest.raises(MusicTokenStoreError) as caught:
        vault.settings()
    assert caught.value.code == "FINJA-542"


def test_openbao_is_only_reached_with_the_pinned_ca_and_without_redirects(mount, bao):
    MusicVault(mount).settings()
    assert len(bao.calls) == 2
    for options in bao.calls:
        assert options["verify"] == str(mount / "ca.crt")
        assert options["allow_redirects"] is False


@pytest.mark.parametrize("address", ["http://bao.example.invalid:8200", "https://user:pw@bao.example.invalid",
                                     "https://bao.example.invalid/path", "https://"])
def test_only_a_plain_https_address_is_used(mount, bao, address):
    (mount / "address").write_text(address, encoding="utf-8")
    vault = MusicVault(mount)
    with pytest.raises(MusicTokenStoreError):
        vault.settings()
    assert bao.calls == []


def test_no_account_is_linked_at_first(mount, bao):
    vault = MusicVault(mount)
    assert vault.load_login() == ""
    assert vault.version == 0


def test_a_renewal_never_replaces_a_newer_login(mount, bao):
    service, script = MusicVault(mount), MusicVault(mount)
    service.save_login("first")
    assert script.load_login() == "first"
    script.save_login("another account")
    with pytest.raises(MusicTokenStoreError):
        service.save_login("renewed first")
    assert service.load_login() == "another account"


def test_a_renewal_that_could_not_be_stored_is_stored_later(mount, bao):
    vault = MusicVault(mount)
    vault.save_login("first")
    bao.down = True
    with pytest.raises(MusicTokenStoreError):
        vault.save_login("renewed")
    bao.down = False
    assert vault.load_login() == "renewed"
    assert bao.records[MusicVault.login_path] == (2, {"refresh_token": "renewed"})


@pytest.fixture
def spotify(monkeypatch):
    sent = []

    def post(url, auth, timeout, data):
        sent.append((url, auth, data))
        return answer(200, {"access_token": "a", "refresh_token": "private-login"})

    monkeypatch.setattr(authorize_spotify.requests, "post", post)
    return sent


def test_linking_an_account_stores_the_login_and_shows_no_secret(mount, bao, spotify, capsys):
    shown = {}

    def paste(_prompt):
        address = capsys.readouterr().out.split()[-1]
        shown.update(parse_qs(urlsplit(address).query))
        return f"https://127.0.0.1:8080/callback?code=one-time&state={shown['state'][0]}"

    authorize_spotify.authorize(MusicVault(mount), ask=paste)
    assert bao.records[MusicVault.login_path] == (1, {"refresh_token": "private-login"})
    assert shown["show_dialog"] == ["true"]
    assert shown["scope"] == [authorize_spotify.SCOPES]
    assert "client_secret" not in shown
    assert spotify[0][2]["code"] == "one-time"
    output = "".join(capsys.readouterr())
    assert "one-time" not in output
    assert "private-login" not in output


@pytest.mark.parametrize("pasted", ["https://127.0.0.1:8080/callback?code=stolen&state=other",
                                    "https://127.0.0.1:8080/callback?code=stolen",
                                    "https://127.0.0.1:8080/callback?error=access_denied", "stolen", ""])
def test_an_answer_from_another_login_is_refused(mount, bao, spotify, pasted):
    vault = MusicVault(mount)
    with pytest.raises(SpotifyReauthorizationRequiredError):
        authorize_spotify.authorize(vault, ask=lambda _prompt: pasted)
    assert spotify == []
    assert MusicVault.login_path not in bao.records


def test_missing_app_settings_are_named_before_the_browser_opens(mount, bao, capsys):
    bao.records[MusicVault.settings_path] = (1, {"SPOTIFY_CLIENT_ID": "app"})
    vault = MusicVault(mount)
    with pytest.raises(SpotifyReauthorizationRequiredError):
        authorize_spotify.authorize(vault)
    assert capsys.readouterr().out == ""
