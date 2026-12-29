"""
Project: Finja - Twitch Interactivity Suite
Module: finja-weather / test_settings.py
Author: J. Apps (JohnV2002 / Sodakiller1)
Version: 1.3.0
Description: The weather service's settings in OpenBao: how they are read and what is refused.
New in v1.3.0: First version.
Copyright (c) 2026 J. Apps - Licensed under the MIT License.
"""
import json

import pytest
import requests

from core import settings as module
from core.exceptions import WeatherSettingsError

ADDRESS = "https://bao.example.invalid:8200"


@pytest.fixture
def mount(tmp_path):
    for name, value in {"address": ADDRESS, "role_id": "role", "secret_id": "secret", "ca.crt": "ca"}.items():
        (tmp_path / name).write_text(value + "\n", encoding="utf-8")
    return tmp_path


@pytest.fixture
def bao(monkeypatch):
    calls = []

    def answer(_session, method, url, **options):
        calls.append((method, url, options))
        response = requests.Response()
        response.status_code = bao_status["now"]
        body = {"auth": {"client_token": "short-lived"}} if url.endswith("/login") else {"data": {"data": {"A": "1"}}}
        response._content = json.dumps(body).encode()
        return response

    bao_status = {"now": 200}
    monkeypatch.setattr(requests.Session, "request", answer)
    calls_and_status = (calls, bao_status)
    return calls_and_status


def test_a_local_run_without_openbao_has_no_settings(tmp_path, bao):
    assert module.load(tmp_path / "missing") == {}
    assert bao[0] == []


def test_the_record_is_read_with_a_pinned_ca_and_without_redirects(mount, bao):
    assert module.load(mount) == {"A": "1"}
    (login, read) = bao[0]
    assert login[2]["json"] == {"role_id": "role", "secret_id": "secret"}
    assert read[:2] == ("GET", f"{ADDRESS}/v1/{module.RECORD}")
    assert read[2]["headers"] == {"X-Vault-Token": "short-lived"}
    for _method, _url, options in bao[0]:
        assert options["verify"] == str(mount / "ca.crt")
        assert options["allow_redirects"] is False


def test_a_mount_that_cannot_be_read_is_reported_instead_of_ignored(tmp_path, bao):
    with pytest.raises(WeatherSettingsError) as caught:
        module.load(tmp_path)
    assert caught.value.code == "FINJA-543"
    assert caught.value.__cause__ is None


def test_a_refusal_is_reported(mount, bao):
    bao[1]["now"] = 403
    with pytest.raises(WeatherSettingsError):
        module.load(mount)


@pytest.mark.parametrize("address", ["http://bao.example.invalid:8200", "https://user:pw@bao.example.invalid",
                                     "https://bao.example.invalid/path", "https://"])
def test_only_a_plain_https_address_is_used(mount, bao, address):
    (mount / "address").write_text(address, encoding="utf-8")
    with pytest.raises(WeatherSettingsError):
        module.load(mount)
    assert bao[0] == []


def test_openbao_wins_over_the_environment(monkeypatch):
    monkeypatch.setenv("WEATHER_PROVIDER", "open-meteo")
    monkeypatch.setattr(module, "settings", {"WEATHER_PROVIDER": " google "})
    assert module.option("WEATHER_PROVIDER") == "google"
    assert module.option("MISSING", "default") == "default"
