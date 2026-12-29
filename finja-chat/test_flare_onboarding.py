"""
Project: Finja Chat System
Module: finja-chat / test_flare_onboarding.py
Author: J. Apps (JohnV2002 / Sodakiller1)
Version: 2.7.1
Description: The song server starts without Spotify credentials, reports unexpected failures
    with structured codes, and its owner-only probe and analytics behave as Flare expects.
New in v2.5.0: First version.
Copyright (c) 2026 J. Apps. Licensed under the MIT License.
"""

from __future__ import annotations

import base64
import os
import importlib
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

server = importlib.import_module("spotify_request_server_env")

from analytics_sender import AnalyticsConfig, AnalyticsSender  # noqa: E402
from core.exceptions import SongRequestUnexpectedError, SpotifyNotConfiguredError  # noqa: E402

ROOT = Path(server.__file__).resolve().parent


@pytest.fixture
def reported(monkeypatch: pytest.MonkeyPatch) -> list:
    seen: list = []
    monkeypatch.setattr(server, "report_failure", lambda error: seen.append(error))
    return seen


def test_spotify_is_only_set_up_when_used(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SPOTIPY_CLIENT_ID", raising=False)
    lazy = server._LazySpotify()
    with pytest.raises(SpotifyNotConfiguredError) as caught:
        lazy.devices()
    assert caught.value.code == "FINJA-103"
    assert "nicht konfiguriert" in str(caught.value)


def test_a_missing_configuration_keeps_answering_and_is_reported(reported, monkeypatch) -> None:
    monkeypatch.delenv("SPOTIPY_CLIENT_ID", raising=False)
    monkeypatch.setattr(server, "sp", server._LazySpotify())
    assert server.list_devices() == []
    assert reported
    assert reported[0].code == "FINJA-513"
    assert isinstance(reported[0].cause, SpotifyNotConfiguredError)


def test_probe_requires_a_signed_request() -> None:
    client = TestClient(server.app)
    assert client.get("/diagnostics/probe").status_code == 401


def test_probe_is_quiet_after_flares_fix(reported, monkeypatch: pytest.MonkeyPatch) -> None:
    from jcomm import Receiver, sign_request

    key = os.urandom(32)
    receiver = Receiver.from_contract(ROOT, {"flare": key})
    monkeypatch.setattr(server, "probe_receiver", receiver)
    path = "/diagnostics/probe"
    headers = sign_request("GET", path, b"", key_id="flare", key=key)
    client = TestClient(server.app)
    response = client.get(path, headers=headers)
    assert response.status_code == 200
    assert response.json() == {"probe": "average_wait_seconds", "value": 0.0}
    assert reported == []


def test_analytics_is_off_without_the_switch() -> None:
    assert server.analytics.enabled is False


def test_a_missing_setting_gets_an_env_fingerprint_so_flare_asks_a_person() -> None:
    config, problem = AnalyticsConfig.from_environment(
        ROOT, {"ANALYTICS_ENABLED": "true", "ANALYTICS_ENDPOINT": "http://analytics-collector:8080",
               "ANALYTICS_KEY": base64.urlsafe_b64encode(os.urandom(32)).decode()})
    assert problem is None
    assert config.project_id == "finja-chat"
    sender = AnalyticsSender(config, root=ROOT, transport=MagicMock(return_value=202), sampler=MagicMock())
    with patch.dict("os.environ", {"SPOTIPY_CLIENT_ID": ""}):
        try:
            server._LazySpotify().devices()  # raises inside the server, as in production
        except SpotifyNotConfiguredError as missing:
            try:
                raise SongRequestUnexpectedError("Device list failed", operation="devices", cause=missing) from missing
            except SongRequestUnexpectedError as error:
                event = sender.record_exception(error)
    assert event is not None
    assert event["error"]["fingerprint"].startswith("env-config-")
    assert event["error"]["affected_file"] == "spotify_request_server_env.py"


def test_every_container_has_a_healthcheck() -> None:
    """Docker and Flare only notice a hanging service that is asked regularly."""
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    services = compose.split("\nservices:\n", 1)[1]
    assert services.count("container_name:") == 3
    assert services.count("    healthcheck:\n") == 3
