"""
Project: Finja - Twitch Interactivity Suite
Module: finja-photos / trips.py
Author: J. Apps (JohnV2002 / Sodakiller1)
Version: 1.1.0
Description: Finds trips among photos: days in a row, far away from where somebody usually is. Only days and
    places are counted here. Nobody looks at a picture, and nothing of it leaves this service.
New in v1.1.0: First version.
Copyright (c) 2026 J. Apps - Licensed under the MIT License.
"""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

AWAY_KM = 50
CELLS = 4  # a quarter of a degree: about 28 by 18 kilometres in Germany
QUIET_DAYS = 2  # so many days without a photo still belong to the same trip
MOST_DAYS = 45  # whoever stays longer lives there
LEAST_PHOTOS = 12
DAYS_FOR_A_HOME = 20  # with fewer days in a year, all years together say where home is
MOST_OF_THEM = 0.6


@dataclass(frozen=True)
class Taken:
    """One photo, as far as it matters here."""

    id: str
    day: str  # 2024-07-03, where it was taken
    kind: str = "photo"
    city: str = ""
    state: str = ""
    country: str = ""
    at: tuple[float, float] | None = None
    camera: bool = False  # made by a camera or a phone. Pictures out of a messenger and screenshots do not know that

    @property
    def place(self) -> str:
        return self.city or self.state or self.country


@dataclass(frozen=True)
class Trip:
    photos: tuple[Taken, ...]

    @property
    def since(self) -> str:
        return self.photos[0].day

    @property
    def until(self) -> str:
        return self.photos[-1].day

    def where(self) -> tuple[str, str]:
        """The smallest name that fits most of the photos, and what it is the name of."""
        placed = [one for one in self.photos if one.at]
        for kind in ("city", "state", "country"):
            name, times = Counter(getattr(one, kind) for one in placed).most_common(1)[0]
            if name and times >= MOST_OF_THEM * len(placed):
                return name, kind
        return Counter(one.place for one in placed).most_common(1)[0][0], "city"


def kilometres(one: tuple[float, float], other: tuple[float, float]) -> float:
    north, east, north2, east2 = map(math.radians, (*one, *other))
    half = math.sin((north2 - north) / 2) ** 2 + math.cos(north) * math.cos(north2) * math.sin((east2 - east) / 2) ** 2
    return 12742 * math.asin(math.sqrt(min(1.0, half)))


def _home(photos: list[Taken]) -> tuple[float, float]:
    """Where somebody is on the most different days. A cell counts with its neighbours, so that no border runs through a home."""
    own, around = defaultdict(set), defaultdict(set)
    for one in photos:
        north, east = (round(part * CELLS) for part in one.at or (0, 0))
        own[north, east].add(one.day)
        for cell in ((north + up, east + right) for up in (-1, 0, 1) for right in (-1, 0, 1)):
            around[cell].add(one.day)
    best = max(own, key=lambda cell: (len(around[cell]), len(own[cell]), cell))
    return best[0] / CELLS, best[1] / CELLS


def _homes(placed: list[Taken]) -> dict[str, tuple[float, float]]:
    """One for every year, because people move."""
    always, years = _home(placed), defaultdict(list)
    for one in placed:
        years[one.day[:4]].append(one)
    return {year: _home(some) if len({one.day for one in some}) >= DAYS_FOR_A_HOME else always for year, some in years.items()}


def _in_a_row(days: Iterable[str], at_home: set[str]) -> list[list[str]]:
    """Days away, as long as nobody was at home in between."""
    rows: list[list[str]] = []
    for day in sorted(days):
        last = rows[-1][-1] if rows else ""
        if last and (date.fromisoformat(day) - date.fromisoformat(last)).days <= QUIET_DAYS + 1 and not any(last < one < day for one in at_home):
            rows[-1].append(day)
        else:
            rows.append([day])
    return rows


def find(photos: list[Taken]) -> list[Trip]:
    """The newest first."""
    placed = [one for one in photos if one.at]
    if not placed:
        return []
    homes = _homes(placed)
    away = {one.id for one in placed if one.at and kilometres(one.at, homes[one.day[:4]]) > AWAY_KM}
    days = {one.day for one in placed if one.id in away}
    at_home = {one.day for one in placed if one.id not in away}
    fitting = defaultdict(list)
    for one in photos:
        # Not every photo knows where it was taken. On a day that was only spent away it still belongs to the trip.
        if one.id in away or (not one.at and one.camera and one.day in days - at_home):
            fitting[one.day].append(one)
    found = []
    for row in _in_a_row(days, at_home):
        trip = Trip(tuple(one for day in row for one in fitting[day]))
        if len(trip.photos) >= LEAST_PHOTOS and (date.fromisoformat(row[-1]) - date.fromisoformat(row[0])).days < MOST_DAYS:
            found.append(trip)
    return found[::-1]
