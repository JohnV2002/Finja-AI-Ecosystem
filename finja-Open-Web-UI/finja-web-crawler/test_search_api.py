"""
Project: Finja - Twitch Interactivity Suite
Module: finja-web-crawler / test_search_api.py
Author: J. Apps (JohnV2002 / Sodakiller1)
Version: 3.0.0
Description: The service itself: who gets in, what comes back, and that a question is kept nowhere.
New in v3.0.0: First version.
Copyright (c) 2026 J. Apps - Licensed under the MIT License.
"""
import json
import logging
import os
import threading

import pytest
from fastapi.testclient import TestClient

import search_api
from core.exceptions import SearchBackendError
from jcomm import Receiver, sign_request
from sources import Found

V3 = "finja-nerven-zentrale-v3"
KEYS = {V3: os.urandom(32), "flare": os.urandom(32)}
QUESTION = {"question": "Geheimnis von Tante Erna", "topic": "history"}


def text(name="Titel", length=10):
    return Found(name, "https://de.wikipedia.org/wiki/x", "Wikipedia (de)", "CC BY-SA", "x" * length)


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(search_api, "receiver", Receiver.from_contract(search_api.ROOT, KEYS))
    monkeypatch.setattr(search_api, "_last_reported", {})
    return TestClient(search_api.app, raise_server_exceptions=False)


def ask(client, body=None, *, caller=V3, method="POST", path="/research", sent=None):
    raw = json.dumps(QUESTION if body is None else body).encode() if method == "POST" else b""
    headers = sign_request(method, path, raw, key_id=caller, key=KEYS[caller])
    if method == "POST":
        headers = {**headers, "content-type": "application/json"}
    return client.request(method, path, content=raw if sent is None else sent, headers=headers)


@pytest.fixture
def topic(monkeypatch):
    def use(*found):
        monkeypatch.setitem(search_api.TOPICS, "history", found)
    return use


def test_a_signed_question_gets_texts_with_their_places(client, topic):
    topic(lambda _words: [text("A")], lambda _words: [text("B")])
    answer = ask(client)
    assert answer.status_code == 200
    assert [one["title"] for one in answer.json()["sources"]] == ["A", "B"]
    assert set(answer.json()["sources"][0]) == {"title", "url", "site", "license", "text"}


@pytest.mark.parametrize(("method", "path"), [("POST", "/research"), ("GET", "/stats"), ("GET", "/diagnostics/probe")])
def test_nobody_gets_in_without_a_signature(client, method, path):
    assert client.request(method, path, json=QUESTION if method == "POST" else None).status_code == 401


def test_nobody_gets_in_when_no_key_is_configured(client, monkeypatch):
    monkeypatch.setattr(search_api, "receiver", Receiver.from_contract(search_api.ROOT, {}))
    assert ask(client).status_code == 401


def test_flare_may_count_but_not_ask(client):
    assert ask(client, caller="flare").status_code == 403
    assert ask(client, caller="flare", method="GET", path="/stats").status_code == 200


def test_a_changed_or_oversized_question_is_refused(client):
    assert ask(client, sent=b'{"question":"other","topic":"history"}').status_code == 401
    assert ask(client, {**QUESTION, "question": "x" * 5000}).status_code == 413


@pytest.mark.parametrize("change", [{"topic": "admin"}, {"question": ""}, {"question": "x" * 301}, {"url": "http://x"},
                                    {"max_chars": 100000}])
def test_only_the_declared_fields_are_taken(client, change):
    assert ask(client, {**QUESTION, **change}).status_code in {400, 422}


def test_one_broken_source_does_not_spoil_the_others(client, topic):
    def broken(_words):
        raise SearchBackendError("site did not answer", backend="site")

    topic(broken, lambda _words: [text("B")])
    assert [one["title"] for one in ask(client).json()["sources"]] == ["B"]


def test_a_site_with_new_answers_is_reported_as_our_work(client, topic, monkeypatch):
    seen = []
    monkeypatch.setattr(search_api.analytics, "record_exception", seen.append)

    def changed(_words):
        return {}["title"]

    topic(changed, lambda _words: [text("B")])
    assert ask(client).status_code == 200
    assert [error.code for error in seen] == ["FINJA-533"]


def test_nothing_found_is_an_answer_but_nobody_there_is_not(client, topic):
    topic(lambda _words: [])
    assert ask(client).json()["sources"] == []

    def broken(_words):
        raise SearchBackendError("site did not answer", backend="site")

    topic(broken)
    assert ask(client).status_code == 502


def test_a_slow_source_is_not_waited_for(client, topic, monkeypatch):
    monkeypatch.setattr(search_api, "SECONDS_TO_ANSWER", 0.2)
    go_on = threading.Event()
    topic(lambda _words: go_on.wait(10) and [], lambda _words: [text("B")])
    try:
        assert [one["title"] for one in ask(client).json()["sources"]] == ["B"]
    finally:
        go_on.set()


def test_the_texts_together_stay_short(client, topic):
    topic(lambda _words: [text("A", 400), text("B", 400), text("C", 90)])
    assert [one["title"] for one in ask(client, {**QUESTION, "max_chars": 500}).json()["sources"]] == ["A", "C"]


def test_too_many_questions_at_once_are_sent_away(client, topic, monkeypatch):
    topic(lambda _words: [text()])
    monkeypatch.setattr(search_api, "_places", threading.BoundedSemaphore(1))
    with search_api._places:
        assert ask(client).status_code == 429
    assert ask(client).status_code == 200


def test_a_question_is_kept_nowhere(client, topic, caplog):
    caplog.set_level(logging.DEBUG)

    def broken(_words):
        raise SearchBackendError("site did not answer", backend="site")

    topic(lambda _words: [text()], broken)
    ask(client)
    counters = ask(client, method="GET", path="/stats").json()
    assert "history: 1 texts" in caplog.text
    assert "Erna" not in caplog.text + json.dumps(counters)
    assert not {"urllib3", "requests"} & {name for name in ("urllib3", "requests")
                                          if logging.getLogger(name).isEnabledFor(logging.ERROR)}


def test_health_is_open_and_the_description_is_not(client):
    assert client.get("/health").json()["ok"] is True
    for path in ("/docs", "/openapi.json", "/redoc"):
        assert client.get(path).status_code == 404


def test_the_experts_of_finja_are_the_topics():
    schema = json.loads((search_api.ROOT / "contracts/communication/web.research.v1.json").read_text(encoding="utf-8"))
    assert set(schema["properties"]["topic"]["enum"]) == set(search_api.TOPICS)
