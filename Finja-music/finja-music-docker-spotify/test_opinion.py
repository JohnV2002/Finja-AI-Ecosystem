"""
Project: Finja - Twitch Interactivity Suite
Module: finja-music-docker-spotify / test_opinion.py
Author: J. Apps (JohnV2002 / Sodakiller1)
Version: 1.7.2
Description: Songs that somebody names: she decides once, keeps it without a trace of the person, and asks
    MusicBrainz politely.
New in 1.7.0: First version.
Copyright (c) 2026 J. Apps - Licensed under the MIT License.
"""
import io
import json
import os
import sys
import threading
from pathlib import Path
from unittest.mock import patch

import pytest
import requests
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
with patch("threading.Thread.start"):  # no background Spotify loop in tests
    import app as app_module

from core.exceptions import MusicLookupError  # noqa: E402
from core.musicbrainz import MusicBrainz, Song, fuzzy, quoted  # noqa: E402
from jcomm import Receiver, sign_request  # noqa: E402

V3 = "finja-nerven-zentrale-v3"
VERSION = app_module.VERSION
KEYS = {V3: os.urandom(32), "flare": os.urandom(32)}
QUEEN = {"title": "Bohemian Rhapsody", "artist": "Queen"}


class Lookup:
    """Stands in for MusicBrainz."""

    ready = True

    def __init__(self) -> None:
        self.asked, self.song, self.down = [], Song("Bohemian Rhapsody", "Queen", "b1a9c0e9"), False

    def find(self, title, artist):
        self.asked.append((title, artist))
        if self.down:
            raise MusicLookupError("MusicBrainz did not answer")
        return self.song


@pytest.fixture
def brain(monkeypatch, tmp_path):
    monkeypatch.setattr(app_module, "MEM_PATH", tmp_path / "memory.json")
    monkeypatch.setattr(app_module, "KB", app_module.KBIndex([{"title": "Levitating", "artist": "Dua Lipa", "tags": ["pop"]}]))
    monkeypatch.setattr(app_module, "SPECIAL_RULES", [{"title_contains": ["sandstorm"], "artist_contains": ["darude"], "react": "IS THIS… SANDSTORM?!", "force_bucket": "like"}])
    monkeypatch.setattr(app_module, "receiver", Receiver.from_contract(ROOT, KEYS))
    lookup = Lookup()
    monkeypatch.setattr(app_module, "musicbrainz", lookup)
    app_module._last_reported.clear()
    lookup.memory = lambda: json.loads((tmp_path / "memory.json").read_text(encoding="utf-8")) if (tmp_path / "memory.json").exists() else {}
    lookup.remember = lambda songs: (tmp_path / "memory.json").write_text(json.dumps(songs), encoding="utf-8")
    return lookup


def ask(body=QUEEN, caller=V3, raw=None):
    data = json.dumps(body).encode() if raw is None else raw
    with TestClient(app_module.app, raise_server_exceptions=False) as client:
        return client.post("/opinion", content=data, headers={"Content-Type": "application/json", **sign_request("POST", "/opinion", data, key_id=caller, key=KEYS[caller])})


def heard(score, **more):
    return {"contexts": {"neutral": {"seen": 3, "score": score, "last_seen": 0}}, **more}


def test_a_new_song_is_decided_once_and_then_stays(brain, monkeypatch):
    first = ask().json()
    assert first["new"] is True and first["found"] is True and (first["title"], first["artist"], first["id"]) == ("Bohemian Rhapsody", "Queen", "b1a9c0e9")
    kept = brain.memory()
    for _ in range(5):  # nobody can talk her into it
        again = ask().json()
        assert (again["feeling"], again["new"]) == (first["feeling"], False)
    assert brain.memory() == kept and len(brain.asked) == 1  # and MusicBrainz is not asked again


@pytest.mark.parametrize("feeling", ["like", "neutral", "dislike"])
def test_what_she_decides_is_what_she_says_later(brain, monkeypatch, feeling):
    monkeypatch.setitem(app_module.REACTIONS, "unknown_policy", {one: float(one == feeling) for one in ("like", "neutral", "dislike")})
    assert ask().json()["feeling"] == ask().json()["feeling"] == feeling


def test_nothing_about_a_person_or_a_time_is_kept(brain):
    ask()
    [(key, entry)] = brain.memory().items()
    assert key == "bohemian rhapsody - queen" and set(entry) == {"contexts", "title", "artist"}
    assert [set(mood) for mood in entry["contexts"].values()] == [{"seen", "score", "last_seen"}] and entry["contexts"]["neutral"]["last_seen"] == 0


@pytest.mark.parametrize(("score", "feeling"), [(10, "love"), (4, "like"), (0.3, "neutral"), (-5, "dislike"), (-10, "hate")])
def test_a_song_she_knows_needs_no_lookup(brain, score, feeling):
    brain.remember({"bohemian rhapsody - queen": heard(score)})
    assert ask({"title": "BOHEMIAN RHAPSODY (Remastered)", "artist": "queen"}).json()["feeling"] == feeling and brain.asked == []


def test_the_spelling_of_musicbrainz_finds_what_she_knows(brain):
    brain.remember({"bohemian rhapsody - queen": heard(8)})
    answer = ask({"title": "bohemian rapsody", "artist": "queen"}).json()
    assert (answer["feeling"], answer["new"], answer["title"]) == ("like", False, "Bohemian Rhapsody") and len(brain.memory()) == 1


@pytest.mark.parametrize(("score", "feeling"), [(9.5, "love"), (5, "like"), (-6, "dislike")])
def test_a_new_song_of_an_artist_she_knows_well(brain, score, feeling):
    brain.remember({"under pressure - queen": heard(score), "innuendo - queen": heard(score)})
    assert ask().json()["feeling"] == feeling


def test_one_song_is_not_enough_to_know_an_artist(brain, monkeypatch):
    monkeypatch.setitem(app_module.REACTIONS, "unknown_policy", {"like": 1, "neutral": 0, "dislike": 0})
    brain.remember({"under pressure - queen": heard(-10)})
    assert ask().json()["feeling"] == "like"


def test_special_songs_keep_her_own_line(brain):
    answer = ask({"title": "Sandstorm", "artist": "Darude"}).json()
    assert (answer["feeling"], answer["saying"], brain.asked, brain.memory()) == ("like", "IS THIS… SANDSTORM?!", [], {})


def test_no_such_song_is_never_learned(brain):
    brain.song = None
    assert ask().json() == {"found": False} and brain.memory() == {}


def test_when_musicbrainz_is_down_nothing_is_learned_and_known_songs_still_work(brain):
    brain.down = True
    assert (ask().status_code, ask().json(), brain.memory()) == (502, {"error": {"code": "FINJA-552"}}, {})
    brain.remember({"bohemian rhapsody - queen": heard(8)})
    assert ask().json()["feeling"] == "like"


def test_an_unreadable_memory_is_never_written_over(brain, tmp_path):
    (tmp_path / "memory.json").write_text("{broken", encoding="utf-8")
    assert ask().status_code == 500 and (tmp_path / "memory.json").read_text(encoding="utf-8") == "{broken"


@pytest.mark.parametrize("body", [{}, {"title": "x"}, {"title": "", "artist": "x"}, {"title": "x" * 201, "artist": "x"}, {"title": 5, "artist": "x"}, {**QUEEN, "guest": "Mia"}])
def test_odd_questions_are_refused(brain, body):
    assert ask(body).status_code in (400, 422) and brain.asked == [] and brain.memory() == {}


def test_only_finja_may_ask(brain):
    assert ask(caller="flare").status_code == 403 and ask(raw=b"x" * 5000).status_code == 413
    with TestClient(app_module.app) as client:
        assert client.post("/opinion", json=QUEEN).status_code == 401 and client.get("/opinion").status_code == 405
    assert brain.asked == []


def test_the_spotify_loop_and_a_question_do_not_lose_each_others_song(brain, monkeypatch):
    brain.remember({"levitating - dua lipa": heard(2)})
    monkeypatch.setattr(app_module.RESULT_CACHE, "get", lambda key: None)
    names = [f"Song {number}" for number in range(12)]

    def learn(name):
        app_module.first_opinion(name, "Somebody")
        app_module.compute_reaction("Levitating", "Dua Lipa")
    threads = [threading.Thread(target=learn, args=(name,)) for name in names]
    for one in threads:
        one.start()
    for one in threads:
        one.join(20)
    memory = brain.memory()
    assert len(memory) == 13 and sum(mood["seen"] for mood in memory["levitating - dua lipa"]["contexts"].values()) == 15


# --- MusicBrainz itself ----------------------------------------------------------------------------------------------

class Web:
    """Stands in for the internet: answers in the shape of the real service from 2026-12-29."""

    def __init__(self, *answers) -> None:
        self.answers, self.asked, self.times, self.clock = list(answers), [], [], lambda: 0.0

    def __call__(self, address, **how):
        self.asked.append((address, how))
        self.times.append(self.clock())
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(answer, Exception):
            raise answer
        status, body, *headers = answer
        made = requests.Response()
        made.headers.update(*headers)
        made.status_code, made.raw = status, io.BytesIO(body if isinstance(body, bytes) else json.dumps(body).encode())
        made.raw.read = (lambda read: lambda size, decode_content=True: read(size))(made.raw.read)
        return made


def found(*songs):
    return 200, {"recordings": [{"id": f"id-{title}", "score": 100, "title": title, "artist-credit": [{"name": name} for name in names]} for title, *names in songs]}


def lookup(*answers, contact="music@example.org", **how):
    web, now = Web(*answers), [100.0]
    slept, web.clock = [], lambda: now[0]

    def sleep(seconds):
        slept.append(round(seconds, 2))
        now[0] += seconds
    return MusicBrainz(contact, VERSION, web, lambda: now[0], sleep), web, slept


def test_only_the_song_goes_out_with_a_name_and_a_contact():
    service, web, _ = lookup(found(("99 Luftballons", "Nena")))
    assert service.find("99 Luftballons", "Nena") == Song("99 Luftballons", "Nena", "id-99 Luftballons")
    [(address, how)] = web.asked
    assert address == "https://musicbrainz.org/ws/2/recording" and how["params"] == {
        "query": '(recording:"99 Luftballons" AND artist:"Nena") OR (recording:(99 AND luftballons~) AND artist:(nena~))', "fmt": "json", "limit": 25}
    assert how["headers"] == {"User-Agent": f"FinjaMusicBrain/{VERSION} ( music@example.org )", "Accept": "application/json"} and how["allow_redirects"] is False and how["timeout"]


@pytest.mark.parametrize("contact", ["", "somebody", "a@b", "x@example.org\r\nCookie: a", "http://example.org", None])
def test_without_a_contact_nobody_is_asked(contact):
    service, web, _ = lookup(found(), contact=contact)
    assert service.ready is False
    with pytest.raises(MusicLookupError):
        service.find("Zeit", "Rammstein")
    assert web.asked == []


def test_a_typing_mistake_finds_the_usual_spelling_and_the_right_artist():
    service, web, _ = lookup(found(("Bohemian Rapsody", "Queen"), ("Bohemian Rhapsody", "Some Cover Band"), ("Something else", "Queen"), ("Bohemian Rhapsody", "Queen"), ("Bohemian Rhapsody (live)", "Queen")))
    assert service.find("bohemian rapsody", "qeen") == Song("Bohemian Rhapsody", "Queen", "id-Bohemian Rhapsody") and len(web.asked) == 1


def test_the_usual_spelling_of_the_artist_wins_too():
    service, _, _ = lookup(found(("Blinding Lights", "The Weekend"), ("Blinding Lights", "The Weeknd"), ("Blinding Lights", "The Weeknd"), ("Blinding Lights", "Teddy Swims")))
    assert service.find("blindign lights", "the weekend").artist == "The Weeknd"


BUSY = (503, {}, {"Retry-After": "1", "X-RateLimit-Zone": "global"})


def test_when_it_is_busy_we_come_back_as_politely_as_it_asks():
    service, web, slept = lookup(BUSY, (503, {}, {"Retry-After": "2"}), (503, {}, {"Retry-After": "soon"}), found(("Zeit", "Rammstein")))
    assert service.find("Zeit", "Rammstein").title == "Zeit" and len(web.asked) == 4
    assert web.times == sorted(web.times) and all(later - earlier > 1.09 for earlier, later in zip(web.times, web.times[1:]))


@pytest.mark.parametrize(("answer", "most"), [(BUSY, 8), ((503, {}, {"Retry-After": "9999"}), 3), ((503, {}, {"X-RateLimit-Zone": "ip", "Retry-After": "1"}), 1)])
def test_but_not_forever_and_not_when_we_are_the_ones_who_are_too_fast(answer, most):
    service, web, _ = lookup(answer)
    with pytest.raises(MusicLookupError):
        service.find("Zeit", "Rammstein")
    assert 1 <= len(web.asked) <= most and web.times[-1] - web.times[0] <= 9.5  # Finja waits for twelve seconds


def test_a_song_of_somebody_else_does_not_count():
    service, _, _ = lookup(found(("Zeit", "Tangerine Dream")))
    assert service.find("Zeit", "Rammstein") is None and service.find("!!!", "???") is None


def test_whoever_would_wait_too_long_is_told_so():
    service, web, _ = lookup(found())
    service._sleep = lambda seconds: None  # everybody comes at the same moment
    with pytest.raises(MusicLookupError, match="Too many"):
        for _ in range(20):
            service._ask("x")
    assert len(web.asked) == 4


@pytest.mark.parametrize("answer", [(500, {}), (302, {}), (200, b"no json"), (200, {"x": 1}), (200, {"recordings": [{"title": "x"}]}), (200, b"x" * (1024 * 1024 + 1)), requests.ConnectionError("https://musicbrainz.org/?query=" + "SECRET".lower())])
def test_whatever_is_wrong_is_one_error_without_the_song(answer):
    service, _, _ = lookup(answer)
    title = "My " + "SECRET".lower() + " song"  # the trace shows lines of code, so the word must not stand in one
    with pytest.raises(MusicLookupError) as wrong:
        service.find(title, "Somebody")
    assert "secret" not in f"{wrong.value} {wrong.value.context} {wrong.value.for_dashboard()}"


def test_nothing_in_a_title_is_an_operator():
    assert quoted('a" OR title:"b\\') == '"a\\" OR title:\\"b\\\\"' and fuzzy("AC/DC (Live) OR *:*") == "(ac AND dc AND or)"
