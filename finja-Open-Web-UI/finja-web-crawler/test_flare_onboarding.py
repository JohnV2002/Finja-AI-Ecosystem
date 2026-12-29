"""
Project: Finja - Twitch Interactivity Suite
Module: finja-web-crawler / test_flare_onboarding.py
Author: J. Apps (JohnV2002 / Sodakiller1)
Version: 3.0.0
Description: What Flare gets to see of the web crawler: our own errors, never trouble with a site.
New in v3.0.0: First version.
Copyright (c) 2026 J. Apps - Licensed under the MIT License.
"""
import base64
import os
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

import search_api
from analytics_sender import AnalyticsConfig, AnalyticsSender
from core.exceptions import CrawlerDiagnosticsProbeError, SearchBackendError
from jcomm import Receiver, sign_request

FLARE_KEY = os.urandom(32)


@pytest.fixture
def reported(monkeypatch):
    seen = []
    monkeypatch.setattr(search_api.analytics, "record_exception", seen.append)
    return seen


def sender():
    config, problem = AnalyticsConfig.from_environment(
        search_api.ROOT, {"ANALYTICS_ENABLED": "true", "ANALYTICS_ENDPOINT": "https://collector.example.invalid:8444",
                          "ANALYTICS_KEY": base64.urlsafe_b64encode(os.urandom(32)).decode()}, version="3.0.0")
    assert problem is None
    assert config.project_id == "finja-web-crawler"
    return AnalyticsSender(config, root=search_api.ROOT, transport=MagicMock(return_value=202), sampler=MagicMock())


def ask_as_flare(monkeypatch, path):
    monkeypatch.setattr(search_api, "receiver", Receiver.from_contract(search_api.ROOT, {"flare": FLARE_KEY}))
    client = TestClient(search_api.app, raise_server_exceptions=False)
    return client.get(path, headers=sign_request("GET", path, b"", key_id="flare", key=FLARE_KEY))


def test_probe_is_quiet_after_flares_fix(reported, monkeypatch):
    """Flare's approved fix (2026-10-26): nothing asked yet now reports 0.0 instead of crashing."""
    response = ask_as_flare(monkeypatch, "/diagnostics/probe")
    assert response.json() == {"probe": "crawl_success_rate", "value": 0.0}
    assert reported == []


def test_an_unexpected_failure_is_reported(reported, monkeypatch):
    monkeypatch.setattr(search_api, "_counters", None)
    response = ask_as_flare(monkeypatch, "/stats")
    assert response.status_code == 500
    assert response.json() == {"error": {"code": "FINJA-533"}}
    assert [error.code for error in reported] == ["FINJA-533"]


def test_trouble_with_a_site_never_reaches_flare():
    assert sender().record_exception(SearchBackendError("site did not answer", backend="site")) is None


def test_analytics_is_off_without_the_switch():
    assert search_api.analytics.enabled is False


def test_an_error_inside_crawler_stats_points_flare_at_it():
    try:
        try:
            search_api.crawl_success_rate(1, None)
        except TypeError as exc:
            raise CrawlerDiagnosticsProbeError("probe", cause=exc) from exc
    except CrawlerDiagnosticsProbeError as error:
        event = sender().record_exception(error)
    assert event["error"]["affected_file"] == "crawler_stats.py"
