"""
Project: Finja - Twitch Interactivity Suite
Module: finja-photos / test_photos_api.py
Author: J. Apps (JohnV2002 / Sodakiller1)
Version: 1.1.0
Description: The service itself: who gets in, what comes back, and that a search is kept nowhere.
New in v1.0.0: First version.
Copyright (c) 2026 J. Apps - Licensed under the MIT License.
"""
import base64
import json
import logging
import os
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

import photos_api
from analytics_sender import AnalyticsConfig, AnalyticsSender
from conftest import ALBUM, KEY, NEW_ALBUM, WEBP, photo
from core.exceptions import PhotoLibraryError, PhotosSettingsError
from jcomm import Receiver, sign_request

V3 = "finja-nerven-zentrale-v3"
KEYS = {V3: os.urandom(32), "flare": os.urandom(32)}
ONE = photo(1)["id"]


@pytest.fixture
def client(monkeypatch, immich):
    monkeypatch.setattr(photos_api, "receiver", Receiver.from_contract(photos_api.ROOT, KEYS))
    monkeypatch.setenv("IMMICH_URL", immich.address)
    monkeypatch.setenv("IMMICH_KEY", KEY)
    with TestClient(photos_api.app, raise_server_exceptions=False) as ready:
        yield ready


@pytest.fixture
def reported(monkeypatch):
    seen = []
    monkeypatch.setattr(photos_api.analytics, "record_exception", seen.append)
    return seen


def ask(client, body=None, *, caller=V3, path="/search", sent=None):
    method = "POST" if path == "/search" or body is not None else "GET"
    raw = json.dumps(body or {}).encode() if method == "POST" else b""
    headers = sign_request(method, path, raw, key_id=caller, key=KEYS[caller]) | ({"content-type": "application/json"} if raw else {})
    return client.request(method, path, content=raw if sent is None else sent, headers=headers)


def test_a_signed_search_gets_photos(client):
    answer = ask(client, {"words": "beach", "since": "2024-01-01"})
    assert answer.status_code == 200
    assert set(answer.json()) == {"photos", "people", "place", "unknown"}
    assert "secret-name" not in answer.text
    assert "43.5" not in answer.text


def test_a_signed_request_gets_a_picture(client):
    answer = ask(client, path=f"/photos/{ONE}/small")
    assert (answer.status_code, answer.content) == (200, WEBP)
    assert (answer.headers["content-type"], answer.headers["cache-control"]) == ("image/webp", "no-store")


def test_nobody_gets_in_without_a_signature_or_as_somebody_else(client, monkeypatch, immich):
    assert client.post("/search", json={}).status_code == 401
    assert client.get(f"/photos/{ONE}/small").status_code == 401
    assert ask(client, caller="flare").status_code == 403
    assert ask(client, {"words": "a"}, sent=b'{"words": "b"}').status_code == 401
    monkeypatch.setattr(photos_api, "receiver", Receiver.from_contract(photos_api.ROOT, {}))
    assert ask(client).status_code == 401
    assert immich.asked == []


@pytest.mark.parametrize("body", [{"words": ""}, {"words": "x" * 201}, {"since": "2024-13-01"}, {"until": "9999-12-31"}, {"since": "yesterday"}, {"kind": "original"}, {"limit": 61}, {"limit": 0},
                                  {"people": []}, {"people": ["a", "b", "c", "d"]}, {"places": "Köln"}, {"withDeleted": True}, {"visibility": "locked"}])
def test_only_agreed_wishes(client, immich, body):
    assert ask(client, body).status_code == 422
    assert immich.asked == []


def test_a_day_that_does_not_exist_is_no_crash(client, reported):
    assert ask(client, {"since": "2024-02-31"}).status_code == 422
    assert reported == []


@pytest.mark.parametrize("path", [f"/photos/{ONE}/original", f"/photos/{ONE}/fullsize", "/photos/1/small", f"/photos/{ONE.upper()}x/small", f"/photos/{ONE}/small?size=original", "/photos/../small"])
def test_only_small_copies_of_one_photo(client, immich, path):
    assert ask(client, path=path).status_code in (404, 422)
    assert immich.asked == []


def test_a_photo_that_is_not_there(client, immich):
    immich.pictures = {}
    assert ask(client, path=f"/photos/{ONE}/large").status_code == 404


def test_albums_over_signed_requests(client, immich):
    assert [one["name"] for one in ask(client, path="/albums").json()["albums"]] == ["Kroatien 2024"]
    assert ask(client, path=f"/albums/{ALBUM}").json()["photos"][0]["id"] == ONE
    assert ask(client, {"name": "Strand", "photos": [ONE]}, path="/albums").json() == {"id": NEW_ALBUM, "name": "Strand", "added": [ONE]}
    assert ask(client, {"name": "Meer", "remove": [ONE]}, path=f"/albums/{NEW_ALBUM}").json() == {"id": NEW_ALBUM, "name": "Meer", "added": [], "removed": [ONE]}
    assert ask(client, path="/trips").json() == {"trips": [], "more": 0, "without_album": 1}


def test_what_is_not_there(client):
    for path, body in ((f"/albums/{NEW_ALBUM}", None), (f"/albums/{NEW_ALBUM}", {"name": "x"}), ("/trips/2024-07-03/2024-07-08", None), ("/trips/2024-02-31/2024-02-31", None)):
        assert ask(client, body, path=path).status_code == 404


@pytest.mark.parametrize(("path", "body"), [
    ("/albums", {"name": "x"}), ("/albums", {"name": "x", "photos": []}), ("/albums", {"name": "", "photos": [ONE]}), ("/albums", {"name": " x", "photos": [ONE]}), ("/albums", {"name": "a\nb", "photos": [ONE]}),
    ("/albums", {"name": "x" * 81, "photos": [ONE]}), ("/albums", {"name": "x", "photos": ["../x"]}), ("/albums", {"name": "x", "photos": [ONE] * 1001}), ("/albums", {"name": "x", "photos": [ONE], "albumUsers": []}),
    (f"/albums/{ALBUM}", {}), (f"/albums/{ALBUM}", {"description": "x"}), (f"/albums/{ALBUM}", {"delete": True}), ("/albums/1", {"name": "x"}), ("/trips/2024-7-3/2024-07-08", None)])
def test_only_agreed_changes(client, immich, path, body):
    assert ask(client, body, path=path).status_code in (404, 422)
    assert immich.asked == []


def test_nobody_else_changes_an_album(client, immich):
    assert client.post("/albums", json={"name": "x", "photos": [ONE]}).status_code == 401
    assert client.get("/albums").status_code == 401
    assert client.get("/trips").status_code == 401
    assert ask(client, {"name": "x"}, caller="flare", path=f"/albums/{ALBUM}").status_code == 403
    assert client.delete(f"/albums/{ALBUM}").status_code == 405
    assert immich.asked == []


def test_a_thousand_photos_fit(client):
    many = [photo(number)["id"] for number in range(1000)]
    assert len(ask(client, {"name": "ä" * 80, "photos": many}, path="/albums").json()["added"]) == 1000


def test_trouble_with_immich_and_with_its_key(client, immich, reported):
    immich.status = 500
    assert (ask(client).status_code, ask(client).json()) == (502, {"error": {"code": "FINJA-545"}})
    immich.status = 403
    assert (ask(client).status_code, ask(client).json()) == (500, {"error": {"code": "FINJA-547"}})


def test_an_unexpected_failure_is_reported_without_the_photo(client, monkeypatch, reported):
    monkeypatch.setattr(photos_api.app.state.library, "picture", MagicMock(side_effect=RuntimeError("bug")))
    answer = ask(client, path=f"/photos/{ONE}/small")
    assert (answer.status_code, answer.json()) == (500, {"error": {"code": "FINJA-546"}})
    [error] = reported
    assert ONE not in f"{error}{error.context}"


def test_too_many_searches_at_once(client, monkeypatch, immich):
    monkeypatch.setattr(photos_api, "_searches", MagicMock(acquire=MagicMock(return_value=False)))
    assert ask(client).status_code == 429
    assert immich.asked == []


def test_a_search_stands_in_no_log(client, immich, caplog):
    with caplog.at_level(logging.DEBUG):
        ask(client, {"words": "Geheimnis", "people": ["Lisa"], "places": ["Split"]})
        ask(client, path=f"/photos/{ONE}/small")
        ask(client, {"name": "Geheimnis", "photos": [ONE]}, path="/albums")
        ask(client, {"name": "Geheimnis 2", "remove": [ONE]}, path=f"/albums/{ALBUM}")
        ask(client, path="/trips")
        immich.status = 500
        ask(client, {"words": "Geheimnis", "people": ["Lisa"]})
    ours = "\n".join(record.getMessage() for record in caplog.records if record.name.startswith(("finja", "urllib3", "requests")))
    assert "search: 2 photos" in ours
    assert not any(word in ours for word in ("Geheimnis", "Lisa", "Split", "Kroatien", ONE, ALBUM, KEY))


def test_health_needs_no_signature_and_says_nothing(client):
    assert set(client.get("/health").json()) == {"ok", "service", "uptime_s"}


def test_without_a_key_it_does_not_even_start(monkeypatch):
    monkeypatch.setenv("IMMICH_KEY", "")
    with pytest.raises(PhotosSettingsError), TestClient(photos_api.app):
        pass


def test_flare_only_hears_of_our_own_errors(library, immich):
    config, problem = AnalyticsConfig.from_environment(
        photos_api.ROOT, {"ANALYTICS_ENABLED": "true", "ANALYTICS_ENDPOINT": "https://collector.example.invalid:8444",
                          "ANALYTICS_KEY": base64.urlsafe_b64encode(os.urandom(32)).decode()}, version="1.1.0")
    assert problem is None
    assert config.project_id == "finja-photos"
    sender = AnalyticsSender(config, root=photos_api.ROOT, transport=MagicMock(return_value=202), sampler=MagicMock())
    assert sender.record_exception(PhotoLibraryError()) is None
    try:
        immich.status = 403
        library.search({})
    except PhotosSettingsError as error:
        event = sender.record_exception(error)
    assert event["error"]["code"] == "FINJA-547"
    assert event["error"]["fingerprint"].startswith("env-")  # work for a person, not for a repair of the code
    assert photos_api.analytics.enabled is False
