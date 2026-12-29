"""
Project: Finja - Twitch Interactivity Suite
Module: finja-music-docker-spotify / core / musicbrainz.py
Author: J. Apps (JohnV2002 / Sodakiller1)
Version: 1.7.2
Description: Asks MusicBrainz whether there is a song. Its core data is CC0, so Finja may keep it forever.
New in 1.7.2: The usual spelling of the artist wins, too: "The Weekend" is The Weeknd.
New in 1.7.1: Asks again when MusicBrainz is busy, one search in place of two, and the usual spelling of a title wins.
Copyright (c) 2026 J. Apps - Licensed under the MIT License.
"""
from __future__ import annotations

import json
import re
import threading
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Any, Optional

import requests

from core.exceptions import MusicLookupError
from core.song_memory import normalize, same_artist

ADDRESS = "https://musicbrainz.org/ws/2/recording"
# Their rule: never more than one request per second, and everybody says how they can be reached.
SECONDS_BETWEEN = 1.1
LONGEST_WAIT_S = 4.0
CONNECT_AND_READ_S = (2.5, 3)
# When it is busy, it sends away two of three requests by chance and asks to come back after a second (seen on 2026-12-29).
LAST_TRY_AFTER_S = 8.0
MOST_PATIENCE_S = 3.0
MAX_BYTES = 1024 * 1024
SIMILAR = 0.8
CONTACT = re.compile(r"[\w.+-]{1,64}@[\w-]{1,63}(?:\.[\w-]{2,63}){1,4}|https://[\w./-]{4,150}")


@dataclass(frozen=True)
class Song:
    title: str
    artist: str
    id: str


def quoted(text: str) -> str:
    """As one phrase of the search language: nothing in it can be an operator."""
    return '"' + re.sub(r'(["\\\\])', r"\\\1", text) + '"'


def fuzzy(text: str) -> str:
    """Every word may be a little different: "rapsody" finds "Rhapsody"."""
    return "(" + " AND ".join(f"{word}~" if len(word) > 3 else word for word in normalize(text).split()[:8]) + ")"


def alike(one: str, other: str) -> bool:
    return SequenceMatcher(None, normalize(one), normalize(other)).ratio() >= SIMILAR


class MusicBrainz:
    def __init__(self, contact: str, version: str, get: Callable[..., Any] = requests.get,
                 clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep) -> None:
        self._agent = f"FinjaMusicBrain/{version} ( {contact} )" if CONTACT.fullmatch(contact or "") else ""
        self._get, self._clock, self._sleep = get, clock, sleep
        self._lock, self._next = threading.Lock(), 0.0

    @property
    def ready(self) -> bool:
        return bool(self._agent)

    def find(self, title: str, artist: str) -> Optional[Song]:
        """The song as MusicBrainz writes it. None: there is no such song. Only the title and the artist go out."""
        if not self._agent:
            raise MusicLookupError("Nobody has stored a contact for MusicBrainz (MUSICBRAINZ_CONTACT)")
        if not normalize(title) or not normalize(artist):
            return None
        found = [song for song in self._ask(f"(recording:{quoted(title)} AND artist:{quoted(artist)}) OR (recording:{fuzzy(title)} AND artist:{fuzzy(artist)})")
                 if alike(song.title, title) and (same_artist(song.artist, artist) or alike(song.artist, artist))]
        if not found:
            return None
        # There are entries with typing mistakes, too, and she would learn them for good: the spelling that most of them have wins.
        names = [(normalize(song.title), normalize(song.artist)) for song in found]
        return found[names.index(Counter(names).most_common(1)[0][0])]

    def _wait(self) -> None:
        """One after the other. Whoever would have to wait too long is told so and does not queue up."""
        with self._lock:
            now = self._clock()
            start = max(now, self._next)
            if start - now > LONGEST_WAIT_S:
                raise MusicLookupError("Too many songs at once")
            self._next = start + SECONDS_BETWEEN
        self._sleep(start - now)

    def _ask(self, query: str) -> list[Song]:
        began, tries = self._clock(), 0
        while True:
            self._wait()
            songs, pause = self._once(query)
            if songs is not None:
                return songs
            if self._clock() - began + pause > LAST_TRY_AFTER_S:
                raise MusicLookupError("MusicBrainz is busy")
            tries += 1
            self._sleep(pause + 0.15 * tries)  # not always at the same moment of their second

    def _once(self, query: str) -> tuple[Optional[list[Song]], float]:
        """The songs, or None and how long to wait when everybody is sent away. When only we are too fast, we stop."""
        try:
            with self._get(ADDRESS, params={"query": query, "fmt": "json", "limit": 25}, timeout=CONNECT_AND_READ_S, stream=True,
                           headers={"User-Agent": self._agent, "Accept": "application/json"}, allow_redirects=False) as answer:
                if answer.status_code == 503 and answer.headers.get("X-RateLimit-Zone", "global") != "ip":
                    asked = answer.headers.get("Retry-After", "1")
                    return None, min(float(asked) if asked.isdecimal() else 1.0, MOST_PATIENCE_S)
                if answer.status_code != 200:
                    raise MusicLookupError("MusicBrainz refused to answer", status_code=answer.status_code)
                body = answer.raw.read(MAX_BYTES + 1, decode_content=True)
            if len(body) > MAX_BYTES:
                raise MusicLookupError("MusicBrainz sent far too much")
            return [Song(str(one["title"])[:200], "".join(str(name["name"]) + str(name.get("joinphrase", "")) for name in one["artist-credit"])[:200], str(one["id"]))
                    for one in json.loads(body)["recordings"]], 0.0
        except requests.RequestException as exc:  # its text holds the whole address with the song
            raise MusicLookupError("MusicBrainz did not answer", problem=type(exc).__name__) from None
        except (ValueError, KeyError, TypeError) as exc:
            raise MusicLookupError("MusicBrainz sent something unreadable", problem=type(exc).__name__) from None
