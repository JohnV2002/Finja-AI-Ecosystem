"""
Project: Finja - Twitch Interactivity Suite
Module: finja-chat / test_request_expiry.py
Author: J. Apps (JohnV2002 / Sodakiller1)
Version: 2.7.1
Description: Song requests, Twitch names and cooldowns are gone after 30 minutes at the latest.
New in v2.7.0: First version (owner's decision of 2026-12-29).
Copyright (c) 2026 J. Apps - Licensed under the MIT License.
"""
import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import spotify_request_server_env as server

HALF_HOUR = 30 * 60


@pytest.fixture
def clock(monkeypatch):
    time = {"now": 1_000_000.0}
    monkeypatch.setattr(server, "now", lambda: time["now"])
    monkeypatch.setattr(server, "MODERATED", True)
    monkeypatch.setattr(server, "track_title_from_uri", lambda uri: "Song")
    server.pending.clear()
    server.cooldown.clear()
    yield time
    server.pending.clear()
    server.cooldown.clear()


def ask(user="Viewer", message="!sr spotify:track:abc", **extra):
    return TestClient(server.app).post("/chat", json={"user": user, "message": message, **extra})


def test_a_request_is_gone_after_half_an_hour(clock):
    ask()
    clock["now"] += HALF_HOUR - 1
    assert len(server.pending_items()) == 1
    clock["now"] += 1
    assert server.pending_items() == []
    assert server.pending == {}
    assert server.cooldown == {}


def test_an_expired_request_cannot_be_accepted(clock):
    ask()
    request_id = next(iter(server.pending))
    clock["now"] += HALF_HOUR
    answer = ask("Mod", f"!accept {request_id}", is_mod=True)
    assert "nicht gefunden" in answer.json()["reply"]


def test_a_long_cooldown_does_not_keep_the_name_longer(clock, monkeypatch):
    monkeypatch.setattr(server, "COOLDOWN_SECS", 24 * 3600)
    ask()
    clock["now"] += HALF_HOUR
    server.expire_requests()
    assert server.cooldown == {}


def test_after_expiry_the_same_viewer_may_ask_again(clock):
    ask()
    clock["now"] += HALF_HOUR
    assert "gespeichert" in ask().json()["reply"]


def test_the_contract_names_the_same_period(clock):
    contract = json.loads((ROOT / "crypto_contract.json").read_text(encoding="utf-8"))
    minutes = {store["lifecycle"]["retention_minutes"] for store in contract["data"]["stores"]}
    assert minutes == {server.REQUEST_TTL // 60}


@pytest.mark.parametrize("body", [{"user": "x", "message": "!sr a", "token": "extra"},
                                  {"user": "x" * 129, "message": "!sr a"},
                                  {"user": "x", "message": "a" * 2049}])
def test_unknown_fields_and_oversized_texts_are_refused(clock, body):
    assert TestClient(server.app).post("/chat", json=body).status_code == 422
