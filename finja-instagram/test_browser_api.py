"""
Project: Finja - Twitch Interactivity Suite
Module: finja-instagram / test_browser_api.py
Author: J. Apps (JohnV2002 / Sodakiller1)
Version: 2.0.0
Description: The service with an invented browser: who gets in, only watching, sleeping.
New in v2.0.0: First version.
Copyright (c) 2026 J. Apps - Licensed under the MIT License.
"""
import asyncio
import base64
import json
import os
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from playwright.async_api import Error as PlaywrightError

import instagram_api as module
import browser_api
from jcomm import Receiver, sign_request

SITE = module.SITE
V3 = "finja-nerven-zentrale-v3"
KEYS = {V3: os.urandom(32), "flare": os.urandom(32)}
ACTIONS = ("/wakeup", "/scroll", "/sleep")


class Button:
    first = property(lambda self: self)

    async def is_visible(self):
        return False


class FakePage:
    """A page that only knows its address and what was done to it."""

    def __init__(self):
        self.url, self.done, self.about = "about:blank", [], {"title": "Titel", "channel": "@kanal"}
        self.after_arrow = f"https://www.{SITE.host}/next"
        self.keyboard = SimpleNamespace(press=self._press)
        self.mouse = SimpleNamespace(click=self._click)

    async def goto(self, url, **_):
        self.url = url
        self.done.append("goto " + url)

    async def _press(self, key):
        self.done.append(key)
        self.url = self.after_arrow

    async def _click(self, *_):
        self.done.append("focus")

    def get_by_role(self, *_, **__):
        return Button()

    async def screenshot(self, **_):
        return b"jpeg"

    async def evaluate(self, _script):
        if isinstance(self.about, Exception):
            raise self.about
        return self.about


@pytest.fixture
def page():
    return FakePage()


@pytest.fixture
def seen(monkeypatch):
    errors = []
    monkeypatch.setattr(module.app.state.reports.analytics, "record_exception", errors.append)
    return errors


@pytest.fixture
def client(monkeypatch, page, seen):
    """The service without its start, so that no real browser is needed."""
    tab = module.app.state.tab
    monkeypatch.setattr(browser_api, "WAKE_S", 0)
    monkeypatch.setattr(browser_api, "NEXT_S", 0)
    monkeypatch.setattr(tab, "lock", asyncio.Lock())
    monkeypatch.setattr(tab, "_page", page)
    monkeypatch.setattr(tab, "_browser", SimpleNamespace(is_connected=lambda: True))
    monkeypatch.setitem(module.app.state._state, "receiver", Receiver.from_contract(module.Path(module.__file__).parent, KEYS))
    return TestClient(module.app, raise_server_exceptions=False)


def ask(client, path, caller=V3, method="POST", body=b""):
    return client.request(method, path, content=body,
                          headers=sign_request(method, path, body, key_id=caller, key=KEYS[caller]))


def test_wake_watch_and_sleep(client, page):
    assert ask(client, "/status", method="GET").json() == {"awake": False, "url": "about:blank"}
    assert ask(client, "/wakeup").json() == {"awake": True, "url": SITE.address}
    seen = ask(client, "/scroll").json()
    assert seen == {"url": f"https://www.{SITE.host}/next", "scrolled": True, "title": "Titel", "channel": "@kanal",
                    "screenshot_b64": base64.b64encode(b"jpeg").decode()}
    assert ask(client, "/sleep").json() == {"awake": False}
    assert "ArrowDown" in page.done


def test_waking_twice_opens_the_site_once(client, page):
    ask(client, "/wakeup")
    ask(client, "/wakeup")
    assert page.done.count("goto " + SITE.address) == 1


def test_there_is_no_way_to_like_or_to_open_an_address(client):
    paths = {route.path for route in module.app.routes}
    assert paths == {"/health", "/status", "/wakeup", "/scroll", "/sleep", "/diagnostics/probe"}
    assert ask(client, "/wakeup", body=b'{"url":"https://example.org"}').status_code == 413


@pytest.mark.parametrize("path", ACTIONS)
def test_nobody_gets_in_without_a_signature(client, page, path):
    assert client.post(path).status_code == 401
    assert ask(client, path, caller="flare").status_code == 403
    assert page.done == []


def test_nobody_gets_in_when_no_key_is_configured(client, monkeypatch):
    monkeypatch.setitem(module.app.state._state, "receiver", Receiver.from_contract(module.Path(module.__file__).parent, {}))
    assert ask(client, "/wakeup").status_code == 401


def test_a_sleeping_browser_does_not_scroll(client, page):
    assert ask(client, "/scroll").status_code == 409
    assert page.done == []


def test_the_tab_does_not_stay_on_a_foreign_page(client, page):
    ask(client, "/wakeup")
    page.after_arrow = f"https://{SITE.host}.evil.example/"
    assert ask(client, "/scroll").status_code == 409
    assert page.url == "about:blank"


def test_a_page_that_looks_different_is_our_work(client, page, seen):
    ask(client, "/wakeup")
    page.about = PlaywrightError("no such element")
    answer = ask(client, "/scroll")
    assert answer.status_code == 200
    assert (answer.json()["title"], answer.json()["channel"]) == ("", "")
    assert [type(error) for error in seen] == [SITE.unexpected]


def test_docker_notices_a_lost_browser(client, monkeypatch):
    assert client.get("/health").json() == {"ok": True, "service": "finja-instagram"}
    monkeypatch.setattr(module.app.state.tab, "_browser", SimpleNamespace(is_connected=lambda: False))
    assert client.get("/health").status_code == 503
    assert ask(client, "/wakeup").status_code == 503


def test_an_unexpected_failure_is_reported(client, page, seen, monkeypatch):
    async def broken(*_, **__):
        # error-contract: allow generic_raise an invented failure of a kind that the service does not know
        raise RuntimeError("something private")

    monkeypatch.setattr(page, "goto", broken)
    answer = ask(client, "/wakeup")
    assert answer.status_code == 500
    assert answer.json() == {"error": {"code": seen[0].code}}
    assert type(seen[0]) is SITE.unexpected


def test_flare_may_run_the_probe(client):
    assert ask(client, "/diagnostics/probe", caller="flare", method="GET").json() == {
        "probe": SITE.probe.__name__, "value": 0.0}


def test_an_idle_browser_goes_to_sleep(client, page, monkeypatch):
    ask(client, "/wakeup")
    tab, turns = module.app.state.tab, []

    async def turn(_seconds):
        turns.append(page.url)
        if len(turns) == 3:
            raise asyncio.CancelledError
        if len(turns) == 2:
            tab.used -= browser_api.IDLE_S + 1

    monkeypatch.setattr(browser_api.asyncio, "sleep", turn)
    monkeypatch.setattr(tab, "lock", asyncio.Lock())
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(tab.sleep_when_idle())
    assert turns == [SITE.address, SITE.address, "about:blank"]


# ── Cookies ────────────────────────────────────────────────────────────────────
def export(*cookies):
    return base64.b64encode(json.dumps(cookies).encode()).decode()


def test_cookies_are_taken_over_in_the_browsers_form():
    one = {"name": "a", "value": "1", "domain": "." + SITE.host, "secure": True, "expirationDate": 1893456000.5,
           "sameSite": "no_restriction"}
    assert browser_api.cookies_from(export(one, {**one, "name": "b", "secure": False, "expirationDate": 0}), SITE.host) == [
        {"name": "a", "value": "1", "domain": "." + SITE.host, "path": "/", "secure": True, "httpOnly": False,
         "sameSite": "None", "expires": 1893456000},
        {"name": "b", "value": "1", "domain": "." + SITE.host, "path": "/", "secure": False, "httpOnly": False,
         "sameSite": "Lax"}]


def test_cookies_of_other_sites_stay_out():
    foreign = [{"name": "a", "value": "1", "domain": domain} for domain in (".bank.example", f"evil{SITE.host}")]
    parted = {"name": "a", "value": "1", "domain": SITE.host, "partitionKey": {}}
    assert browser_api.cookies_from(export(*foreign, parted), SITE.host) == []


@pytest.mark.parametrize("broken", ["no base64!", base64.b64encode(b"{}").decode(), base64.b64encode(b"nope").decode(),
                                    export({"name": "only"})])
def test_unusable_cookies_are_a_task_for_a_person(client, seen, broken):
    asyncio.run(browser_api._log_in(module.app.state.tab, module.app.state.reports, broken))
    assert [type(error) for error in seen] == [SITE.cookies_invalid]
    assert broken not in f"{seen[0]} {seen[0].context}"


def test_a_missing_chrome_stops_the_service(monkeypatch, seen):
    async def nobody_there(_tab):
        raise OSError("refused")

    monkeypatch.setattr(browser_api.Tab, "connect", nobody_there)
    client = TestClient(module.app)
    with pytest.raises(SITE.chrome_unreachable):
        client.__enter__()
    assert [type(error) for error in seen] == [SITE.chrome_unreachable]


def test_analytics_is_off_without_the_switch():
    assert module.app.state.reports.analytics.enabled is False
