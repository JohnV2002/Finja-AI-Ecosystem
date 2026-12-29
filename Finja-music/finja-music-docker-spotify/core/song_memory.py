"""
Project: Finja - Twitch Interactivity Suite
Module: finja-music-docker-spotify / core/song_memory.py
Author: J. Apps (JohnV2002 / Sodakiller1)
Version: 1.7.0
Description: Finja's own song memory: which songs are the same, what she feels about one overall, and
    how the memory of earlier versions becomes today's. It knows songs and feelings, never people.
New in 1.6.0: First version (songs of the versions before 1.0 are taken over).
Copyright (c) 2026 J. Apps - Licensed under the MIT License.
"""
from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from datetime import datetime
from typing import Any, Optional

LIMIT = 10.0
DAY = 86400
FEELINGS = ("like", "neutral", "dislike")
ARTIST_SEPARATORS = re.compile(r",|&|;|/|\b(?:feat|featuring|ft|vs|x|and|und|with)\b\.?")


def normalize(text: str) -> str:
    """Lower case without brackets, "feat." and punctuation, so spellings of one song meet."""
    text = text.lower().strip()
    text = re.sub(r"[\(\[][^()\[\]]*[\)\]]", "", text)  # NOSONAR
    text = text.replace("&", "and")
    text = re.sub(r"\bfeat\.?\b|\bfeaturing\b", "", text)
    text = re.sub(r"[^\w\s]", " ", text)
    return re.sub(r"\s{2,}", " ", text).strip()


def same_artist(one: str, other: str) -> bool:
    """Whether two artist lines name the same act: a shared name, or one line inside the other."""
    names, others = ({normalize(name) for name in ARTIST_SEPARATORS.split(line.lower())} - {""} for line in (one, other))
    if names & others:
        return True
    words, other_words = set(normalize(one).split()), set(normalize(other).split())
    return bool(words and other_words) and (words <= other_words or other_words <= words)


def clamp(score: float) -> float:
    return max(-LIMIT, min(LIMIT, score))


def overall_score(entry: dict) -> float:
    """What Finja feels about a song over all moods; a mood she never heard it in starts there."""
    return clamp(sum(mood.get("score", 0.0) for mood in entry.get("contexts", {}).values()))


def artist_feeling(memory: dict, artist: str) -> Optional[float]:
    """How she feels about the songs of one artist on average. None when she knows fewer than two of them."""
    name = normalize(artist)
    scores = [overall_score(entry) for key, entry in memory.items()
              if name and isinstance(entry, dict) and (key.endswith(f" - {name}") or normalize(str(entry.get("artist", ""))) == name)]
    return sum(scores) / len(scores) if len(scores) > 1 else None


def is_old(entry: Any) -> bool:
    """Earlier versions counted like/neutral/dislike instead of keeping a score."""
    return isinstance(entry, dict) and "total" in entry and "title" in entry


def split_old(memory: dict) -> tuple[dict, dict]:
    """Today's entries and the old ones of a memory file, the old ones by their old key."""
    songs = memory.get("songs")
    old = {key: entry for key, entry in songs.items() if is_old(entry)} if isinstance(songs, dict) else {}
    old.update({key: entry for key, entry in memory.items() if key != "songs" and is_old(entry)})
    today = {key: entry for key, entry in memory.items() if key != "songs" and not is_old(entry)}
    return today, old


def _day(stamp: Any) -> int:
    try:
        seconds = int(datetime.fromisoformat(str(stamp)).timestamp())
    except ValueError:
        return 0
    return seconds - seconds % DAY


def _unfaded(old: dict) -> dict[str, dict]:
    """The counts per mood as they once were: earlier versions let them fade, only ``total`` is complete."""
    moods = {name: dict(counts) for name, counts in old.get("contexts", {}).items()}
    last = old.get("last") or {}
    for feeling in FEELINGS:
        whole = float(old["total"].get(feeling) or 0)
        left = sum(float(counts.get(feeling) or 0) for counts in moods.values())
        if left > 0:
            for counts in moods.values():
                counts[feeling] = float(counts.get(feeling) or 0) * max(1.0, whole / left)
        elif whole > 0:
            mood = moods.setdefault(str(last.get("context") or "neutral"), {"last_ts": last.get("ts")})
            mood[feeling] = whole
    return moods


def _convert_mood(counts: dict) -> dict:
    like, neutral, dislike = (float(counts.get(feeling) or 0) for feeling in FEELINGS)
    # The same steps a reaction of today makes: +1, -1 and +0.1.
    return {"seen": round(like + neutral + dislike), "score": clamp(like - dislike + 0.1 * neutral),
            "last_seen": _day(counts.get("last_ts"))}


def _add(entry: dict, old: dict) -> None:
    for name, counts in _unfaded(old).items():
        mood, known = _convert_mood(counts), entry["contexts"].get(name)
        if known:
            mood = {"seen": known.get("seen", 0) + mood["seen"], "score": clamp(known.get("score", 0.0) + mood["score"]),
                    "last_seen": max(known.get("last_seen", 0), mood["last_seen"])}
        entry["contexts"][name] = mood


def adopt(memory: dict, imports: Iterable[dict], archive: dict,
          identify: Callable[[str, str], Optional[tuple[str, str, str]]]) -> tuple[dict, dict, dict]:
    """Merge old entries into today's format: (new memory, everything old as it was, counts).

    ``identify`` turns title and artist into (key, title, artist), or None when it is no song. Imported
    entries that are already in the archive were adopted before and are not counted twice.
    """
    today, waiting = split_old(memory)
    for source in imports:
        for key, entry in split_old(source)[1].items():
            newer = str(entry.get("last", {}).get("ts")) > str(waiting.get(key, {}).get("last", {}).get("ts", ""))
            if key not in archive and newer:
                waiting[key] = entry
    counts = {"adopted": 0, "new": 0, "no song": 0}
    for old in waiting.values():
        song = identify(str(old.get("title", "")), str(old.get("artist", "")))
        if song is None:
            counts["no song"] += 1
            continue
        key, title, artist = song
        counts["new"] += key not in today
        counts["adopted"] += 1
        entry = today.setdefault(key, {"contexts": {}})
        entry.setdefault("title", title)
        entry.setdefault("artist", artist)
        _add(entry, old)
    return today, {**archive, **waiting}, counts
