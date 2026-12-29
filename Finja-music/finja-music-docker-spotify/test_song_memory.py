"""
Project: Finja - Twitch Interactivity Suite
Module: finja-music-docker-spotify / test_song_memory.py
Author: J. Apps (JohnV2002 / Sodakiller1)
Version: 1.7.2
Description: Finja's song memory: old songs are taken over once and completely, songs of different
    artists stay apart, loves and dislikes stay.
New in 1.6.0: First version.
Copyright (c) 2026 J. Apps - Licensed under the MIT License.
"""
import copy
import importlib
import json
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
with patch("threading.Thread.start"):  # no background Spotify loop in tests
    app_module = importlib.import_module("app")

from core.song_memory import overall_score, same_artist

STAMP = "2025-09-20T13:17:29.270439Z"
DAY = 1758326400  # 2025-09-20, midnight UTC


def old(title, artist, like=0.0, neutral=0.0, dislike=0.0, mood="ets2", stamp=STAMP):
    counts = {"like": like, "neutral": neutral, "dislike": dislike}
    return {"title": title, "artist": artist, "tags": [], "total": counts,
            "contexts": {mood: {**counts, "last_ts": stamp}}, "last": {"ts": stamp, "bucket": "like", "context": mood}}


@pytest.fixture
def brain(monkeypatch, tmp_path):
    """Finja with a small song database and an empty memory of her own."""
    monkeypatch.setattr(app_module, "MEM_PATH", tmp_path / "memory.json")
    monkeypatch.setattr(app_module, "IMPORT_DIR", tmp_path / "import")
    monkeypatch.setattr(app_module, "KB", app_module.KBIndex([
        {"title": "Change", "artist": "Pale Waves", "tags": ["indie"]},
        {"title": "Levitating", "artist": "Dua Lipa", "tags": ["pop"]},
        {"title": "Ievan Polkka", "artist": "Hatsune Miku", "tags": ["vocaloid"]}]))
    monkeypatch.setattr(app_module, "SPECIAL_RULES", [])
    app_module.RESULT_CACHE.data.clear()
    (tmp_path / "import").mkdir()

    def start(memory, **imports):
        (tmp_path / "memory.json").write_text(json.dumps(memory), encoding="utf-8")
        for name, content in imports.items():
            (tmp_path / "import" / f"{name}.json").write_text(json.dumps(content), encoding="utf-8")
        app_module.adopt_old_songs()
        return json.loads((tmp_path / "memory.json").read_text(encoding="utf-8"))

    start.folder = tmp_path
    return start


def test_an_old_song_becomes_one_of_today(brain):
    memory = brain({"songs": {"levitating|dua lipa": old("Levitating", "Dua Lipa", like=4, neutral=2, dislike=1)}})
    assert memory == {"levitating - dua lipa": {"title": "Levitating", "artist": "Dua Lipa", "contexts": {
        "ets2": {"seen": 7, "score": pytest.approx(3.2), "last_seen": DAY}}}}


def test_todays_songs_keep_what_they_have(brain):
    today = {"contexts": {"offline": {"seen": 5, "score": 1.2, "last_seen": 1797069616.4}}}
    memory = brain({"levitating - dua lipa": copy.deepcopy(today), "other - song": copy.deepcopy(today),
                    "songs": {"a": old("Levitating", "Dua Lipa", like=2)}})
    assert memory["other - song"] == today
    assert memory["levitating - dua lipa"]["contexts"]["offline"] == today["contexts"]["offline"]
    assert memory["levitating - dua lipa"]["contexts"]["ets2"]["score"] == 2


def test_what_had_faded_comes_back_whole(brain):
    entry = old("Levitating", "Dua Lipa", like=10, dislike=1)
    entry["contexts"] = {"ets2": {"like": 0.5, "neutral": 0, "dislike": 0, "last_ts": STAMP},
                         "neutral": {"like": 1.5, "neutral": 0, "dislike": 0, "last_ts": STAMP}}
    moods = brain({"songs": {"a": entry}})["levitating - dua lipa"]["contexts"]
    assert sum(mood["seen"] for mood in moods.values()) in (10, 11, 12)
    assert overall_score({"contexts": moods}) == pytest.approx(9)


def test_spellings_of_one_song_are_added_up_and_no_feeling_leaves_the_scale(brain):
    memory = brain({"songs": {"levitating|dua lipa": old("Levitating", "Dua Lipa", like=8),
                              "levitating|dua lipa dababy": old("Levitating (feat. DaBaby)", "Dua Lipa, DaBaby", like=9)}})
    assert list(memory) == ["levitating - dua lipa"]
    assert memory["levitating - dua lipa"]["contexts"]["ets2"] == {"seen": 17, "score": 10.0, "last_seen": DAY}


def test_the_same_title_of_another_artist_is_another_song(brain):
    memory = brain({"songs": {"change::neffex": old("Change", "NEFFEX", like=3), "change|pale waves": old("Change", "Pale Waves", dislike=3)}})
    assert memory["change - neffex"]["contexts"]["ets2"]["score"] == 3
    assert memory["change - pale waves"]["contexts"]["ets2"]["score"] == -3
    assert app_module.find_kb_entry("Change", "NEFFEX") is None
    assert app_module.find_kb_entry("Change", "")["artist"] == "Pale Waves"


def test_title_and_artist_the_wrong_way_round_are_put_right(brain):
    assert list(brain({"songs": {"a": old("Hatsune Miku", "Ievan Polkka", like=1)}})) == ["ievan polkka - hatsune miku"]


def test_everything_old_is_kept_as_it_was(brain):
    before = {"songs": {"a": old("Levitating", "Dua Lipa", like=1), "|": old("", ""), "it|": old("It", "")}}
    memory = brain(before)
    assert list(memory) == ["levitating - dua lipa"]
    assert json.loads((brain.folder / "old_songs.json").read_text(encoding="utf-8")) == before["songs"]
    assert json.loads((brain.folder / "memory.before-1.6.0.json").read_text(encoding="utf-8")) == before


def test_another_start_counts_nothing_twice(brain):
    imported = {"songs": {"a": old("Levitating", "Dua Lipa", like=1), "b": old("Change", "NEFFEX", like=2)}}
    first = brain({"songs": {"a": old("Levitating", "Dua Lipa", like=1)}}, pc=imported)
    assert first["levitating - dua lipa"]["contexts"]["ets2"]["seen"] == 1
    assert first["change - neffex"]["contexts"]["ets2"]["seen"] == 2
    app_module.adopt_old_songs()
    assert json.loads((brain.folder / "memory.json").read_text(encoding="utf-8")) == first


def test_the_newer_copy_of_a_song_wins(brain):
    newer = {"songs": {"a": old("Levitating", "Dua Lipa", like=5, stamp="2026-07-18T10:00:00Z")}}
    memory = brain({"songs": {"a": old("Levitating", "Dua Lipa", like=4)}}, pc=newer)
    assert memory["levitating - dua lipa"]["contexts"]["ets2"]["seen"] == 5


@pytest.mark.parametrize("broken", ["memory.json", "old_songs.json", "import/pc.json"])
def test_nothing_is_written_when_a_file_cannot_be_read(brain, broken, monkeypatch):
    monkeypatch.setattr(app_module, "report_failure", lambda error: None)
    brain({}, pc={})
    content = {"songs": {"a": old("Levitating", "Dua Lipa", like=1)}}
    (brain.folder / "memory.json").write_text(json.dumps(content), encoding="utf-8")
    (brain.folder / broken).write_text("{", encoding="utf-8")
    before = {path: path.read_bytes() for path in brain.folder.rglob("*.json")}
    app_module.adopt_old_songs()
    assert {path: path.read_bytes() for path in brain.folder.rglob("*.json")} == before


@pytest.mark.parametrize(("one", "other", "same"), [
    ("Dua Lipa, Don Diablo, DaBaby", "Dua Lipa", True), ("NEFFEX", "Josh A, NEFFEX", True),
    ("David Guetta x Sia", "David Guetta,Sia", True), ("Hurts & Purple Disco Machine", "Purple Disco Machine", True),
    ("Demi Lovato", "Asleep Again", False), ("NEFFEX", "Pale Waves", False), ("", "Bon Jovi", False)])
def test_who_counts_as_the_same_artist(one, other, same):
    assert same_artist(one, other) is same


def tier_of(monkeypatch, title, artist, context="offline"):
    seen = []
    monkeypatch.setattr(app_module, "active_context", lambda: (context, {}))
    monkeypatch.setitem(app_module.REACTIONS, "explore", {"enabled": False})
    monkeypatch.setitem(app_module.REACTIONS, "bias", {})
    monkeypatch.setattr(app_module, "ARTIST_PREFS", {})
    monkeypatch.setattr(app_module, "reaction_from_tier", lambda tier: seen.append(tier) or tier)
    app_module.RESULT_CACHE.data.clear()
    app_module.compute_reaction(title, artist)
    return seen


def test_she_loves_an_old_favourite_in_a_mood_she_never_heard_it_in(brain, monkeypatch):
    brain({"songs": {"a": old("Plastic Cup", "Forever Tired", like=13)}})  # not in the database
    assert [tier_of(monkeypatch, "Plastic Cup", "Forever Tired")[0] for _ in range(3)] == ["love"] * 3


def test_she_remembers_that_she_does_not_like_a_song(brain, monkeypatch):
    brain({"songs": {"a": old("Levitating", "Dua Lipa", dislike=4)}})
    assert [tier_of(monkeypatch, "Levitating", "Dua Lipa")[0] for _ in range(3)] == ["dislike"] * 3
    memory = json.loads((brain.folder / "memory.json").read_text(encoding="utf-8"))
    assert memory["levitating - dua lipa"]["contexts"]["offline"]["score"] == -7


def test_feelings_do_not_fade_by_default():
    assert app_module.MEM_CFG["decay"]["enabled"] is False


def test_a_dislike_fades_towards_zero_and_is_not_wiped_when_fading_is_on(monkeypatch):
    monkeypatch.setitem(app_module.MEM_CFG, "decay", {"enabled": True, "half_life_days": 90, "floor": 0.0})
    entry = {"contexts": {mood: {"score": score, "last_seen": app_module.time.time() - 90 * 86400}
                          for mood, score in {"a": -8.0, "b": 8.0}.items()}}
    app_module.apply_decay(entry)
    assert entry["contexts"]["a"]["score"] == pytest.approx(-4, abs=0.01)
    assert entry["contexts"]["b"]["score"] == pytest.approx(4, abs=0.01)


def test_a_loved_song_gets_a_real_answer(monkeypatch):
    monkeypatch.setitem(app_module.REACTIONS, "sets", {"like": ["yes"], "neutral": ["ok"], "dislike": ["no"]})
    assert [app_module.reaction_from_tier(tier) for tier in ("love", "like", "neutral", "dislike", "hate")] == [
        "yes", "yes", "ok", "no", "no"]


def test_a_mood_without_the_song_is_not_called_worse(brain):
    contexts = {"neutral": {"seen": 5, "score": 6.0, "last_seen": DAY}}
    texts = {"better_other": {"like": ["better in {best}"]}, "fits_here": {"like": ["fits"]}}
    assert app_module._resolve_cross_context_tail(contexts, "offline", "love", {}, texts) == ""
