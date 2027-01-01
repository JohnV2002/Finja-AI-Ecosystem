"""
Project: Finja - Twitch Interactivity Suite
Module: finja-photos / immich.py
Author: J. Apps (JohnV2002 / Sodakiller1)
Version: 1.1.0
Description: Everything this service can do with the photo library: search, fetch a small copy of one
    picture, and put photos into albums. There is no way in here to change, delete or fetch a photo itself.
New in v1.1.0: Albums: list, make, fill and rename them, and take photos out again. And trips among the
    photos that are in no album yet.
Copyright (c) 2026 J. Apps - Licensed under the MIT License.
"""
from __future__ import annotations

import io
import json
import re
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from typing import Any
from urllib.parse import urlsplit

import requests
from PIL import Image
from requests.adapters import HTTPAdapter

from core.exceptions import PhotoLibraryError, PhotosSettingsError
from trips import LEAST_PHOTOS, Taken, find

SIZES = {"small": "thumbnail", "large": "preview"}  # Immich has made both itself; "fullsize" would be the original
LOOKING = {"asset.read", "asset.view", "person.read"}
ALBUMS = {"album.read", "album.create", "album.update", "albumAsset.create", "albumAsset.delete"}
RIGHTS = (LOOKING, LOOKING | ALBUMS)  # what the key may do: exactly one of these, not less and above all not more
KINDS = {"IMAGE": "photo", "VIDEO": "video"}
MOST_PICTURE_BYTES = 6_000_000
MOST_ANSWER_BYTES = 8_000_000
SECONDS = (3, 20)
SECONDS_BY_LOOKS = (3, 50)  # after a break Immich loads its model from the disk first: 39 seconds were measured
SMALL_PIXELS, SMALL_BYTES, MOST_PIXELS = 400, 40_000, 40_000_000
AT_ONCE = 12
CHECK_AGAIN = 3600  # seconds
USUAL_LIMIT = 48
MOST_IN_AN_ANSWER = 2000  # photos of one album or one trip
MOST_PAGES = 100  # with a thousand photos each
MOST_TRIPS = 12
REMEMBER_TRIPS = 1800  # seconds


def plain(name: str) -> str:
    """ "Köln" and "koln" are the same place."""
    letters = unicodedata.normalize("NFKD", name.casefold())
    return " ".join(re.sub(r"[^\w]+", " ", "".join(one for one in letters if not unicodedata.combining(one))).split())


def shrink(data: bytes) -> bytes:
    """How large Immich makes its smallest copy is a setting there: 1440 pixels and a megabyte is possible, and a page shows many of them."""
    try:
        with Image.open(io.BytesIO(data), formats=("JPEG", "WEBP")) as picture:
            if picture.width * picture.height > MOST_PIXELS:
                raise PhotoLibraryError("Immich sent a picture that is far too large")
            picture.draft("RGB", (SMALL_PIXELS, SMALL_PIXELS))  # a JPEG is not even unpacked in full
            small = picture.convert("RGB")
            small.thumbnail((SMALL_PIXELS, SMALL_PIXELS))
            packed = io.BytesIO()
            small.save(packed, "WEBP", quality=78)
            return packed.getvalue()
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise PhotoLibraryError("Immich sent a broken picture", problem=type(exc).__name__) from None


def closest(wanted: list[str], known: list[str]) -> str:
    """The name as Immich writes it: the same one, or the shortest one that begins with it ("Frankfurt" → "Frankfurt am Main")."""
    names = {plain(name): name for name in reversed(known) if name}
    for one in map(plain, wanted):
        if one in names:
            return names[one]
    longer = [name for one in map(plain, wanted) if one for flat, name in names.items() if flat.startswith(f"{one} ")]
    return min(longer, key=len, default="")


class Library:
    def __init__(self, address: str, key: str) -> None:
        parts = urlsplit(address)
        neighbour = parts.scheme == "http" and "." not in (parts.hostname or ".")  # a container in the same Docker network
        if not key or not parts.hostname or parts.username or parts.path not in ("", "/") or not (neighbour or parts.scheme == "https"):
            raise PhotosSettingsError("IMMICH_URL or IMMICH_KEY is not configured, or not allowed")
        self._address = address.rstrip("/")
        self._session = requests.Session()
        self._session.trust_env = False
        # communication-contract: allow CM-SIG-001 Immich is no service of ours and only knows API keys; ours stays inside one Docker network
        self._session.headers.update({"x-api-key": key, "User-Agent": "finja-photos"})
        for scheme in ("http://", "https://"):
            self._session.mount(scheme, HTTPAdapter(pool_maxsize=AT_ONCE, pool_block=True))
        self._checked, self._albums_too = 0.0, False
        self._trips: tuple[float, dict[tuple[str, str], tuple[Taken, ...]]] = 0.0, {}  # only in here, so that looking at one does not count everything again

    def _ask(self, method: str, path: str, most: int, *, query: dict[str, str] | None = None, body: dict[str, Any] | None = None,
             seconds: tuple[int, int] = SECONDS, one: bool = False) -> bytes | None:
        """None: there is no such thing, or this key must not see it (Immich makes no difference). one: it is about one thing that may be gone."""
        try:
            with self._session.request(method, f"{self._address}/api{path}", params=query, json=body, timeout=seconds,
                                       allow_redirects=False, stream=True) as answer:
                if answer.status_code in (401, 403):
                    raise PhotosSettingsError(f"Immich answers HTTP {answer.status_code}: the key is not valid, or a permission is missing")
                if answer.status_code in (400, 404) and (one or method == "GET"):
                    return None
                if answer.status_code not in (200, 201):
                    raise PhotoLibraryError(status=answer.status_code)
                data = b""
                for piece in answer.iter_content(65536):
                    data += piece
                    if len(data) > most:
                        raise PhotoLibraryError("Immich sent far too much")
                return data
        except requests.RequestException as exc:  # its text can hold an address, so only its kind is kept
            raise PhotoLibraryError(problem=type(exc).__name__) from None

    def _read(self, method: str, path: str, **more: Any) -> Any:
        try:
            return json.loads(self._ask(method, path, MOST_ANSWER_BYTES, **more) or b"null")
        except ValueError:
            raise PhotoLibraryError("Immich sent something that is not JSON") from None

    def _check_the_key(self, albums: bool = False) -> None:
        """A key that may delete photos is refused here, even though nothing in here would ever delete one."""
        if not self._checked or time.monotonic() - self._checked >= CHECK_AGAIN:
            has = set((self._read("GET", "/api-keys/me") or {}).get("permissions", ()))
            if has not in RIGHTS:
                raise PhotosSettingsError(f"The key for Immich is not configured as agreed. Too much: {sorted(has - RIGHTS[1])}, missing: {sorted(RIGHTS[1] - has)}")
            self._checked, self._albums_too = time.monotonic(), has == RIGHTS[1]
        if albums and not self._albums_too:
            raise PhotosSettingsError(f"The key for Immich is not configured for albums. Missing: {sorted(ALBUMS)}")

    # --- pictures

    def picture(self, photo: str, size: str) -> tuple[bytes, str] | None:
        """A small copy and what it is. Only what really is a JPEG or a WebP goes on, whatever Immich calls it."""
        self._check_the_key()
        data = self._ask("GET", f"/assets/{photo}/thumbnail", MOST_PICTURE_BYTES, query={"size": SIZES[size]})
        if data is None:
            return None
        kind = "image/jpeg" if data[:3] == b"\xff\xd8\xff" else "image/webp" if data[:4] == b"RIFF" and data[8:12] == b"WEBP" else ""
        if not kind:
            raise PhotoLibraryError("Immich sent something that is no picture")
        return (shrink(data), "image/webp") if size == "small" and len(data) > SMALL_BYTES else (data, kind)

    # --- search

    def _person(self, name: str) -> dict[str, Any] | None:
        found = [one for one in self._read("GET", "/search/person", query={"name": name}) or () if one.get("name") and not one.get("isHidden")]
        fitting = closest([name], [one["name"] for one in found])
        return next((one for one in found if one["name"] == fitting), None)

    def _place(self, names: list[str]) -> dict[str, str]:
        """Immich only finds a place under the exact name that stands with its photos."""
        for kind in ("city", "country", "state"):
            if name := closest(names, self._read("GET", "/search/suggestions", query={"type": kind}) or []):
                return {kind: name}
        return {}

    def search(self, wish: dict[str, Any]) -> dict[str, Any]:
        """The photos that fit best, or without words the newest first. `unknown` says what of the wish Immich does not know."""
        self._check_the_key()
        words, limit, unknown = wish.get("words", ""), wish.get("limit", USUAL_LIMIT), []
        asked: dict[str, Any] = {"visibility": "timeline", "withExif": True, "size": limit}
        if "album" in wish:
            if (album := self._album_called(wish["album"])) is None:
                return {"photos": [], "people": [], "place": "", "unknown": ["album"]}
            asked["albumIds"] = [album["id"]]
        people = [self._person(name) for name in wish.get("people", ())]
        if None in people:  # photos of somebody else would be a wrong answer
            return {"photos": [], "people": [], "place": "", "unknown": ["person"]}
        if people:
            asked["personIds"] = [one["id"] for one in people]
        place = self._place(wish["places"]) if "places" in wish else {}
        if "places" in wish and not place:  # not every photo knows where it was taken, but perhaps it can be seen
            unknown.append("place")
            words = f"{words} {wish['places'][0]}".strip()
        asked |= place | ({"ocr": wish["text"]} if "text" in wish else {})
        if "kind" in wish:
            asked["type"] = {name: kind for kind, name in KINDS.items()}[wish["kind"]]
        first, last = wish.get("since", ""), wish.get("until", "9999")
        # Immich compares with the time in Greenwich, people mean the day where the photo was taken. So a little more is asked for, and then sorted out.
        if "since" in wish:
            asked["takenAfter"] = f"{date.fromisoformat(first) - timedelta(days=1)}T00:00:00Z"
        if "until" in wish:
            asked["takenBefore"] = f"{date.fromisoformat(last) + timedelta(days=2)}T00:00:00Z"
        if "since" in wish or "until" in wish:
            asked["size"] = limit * 4
        answer = self._read("POST", "/search/smart", body=asked | {"query": words}, seconds=SECONDS_BY_LOOKS) if words else self._read("POST", "/search/metadata", body=asked)
        photos = [self._photo(one) for one in self._items(answer)[0]]
        return {"photos": [one for one in photos if first <= one["day"] <= last][:limit], "people": [one["name"] for one in people],
                "place": next(iter(place.values()), ""), "unknown": unknown}

    @staticmethod
    def _items(answer: Any) -> tuple[list[Taken], bool]:
        """What may be seen of an answer, and whether there is another page. Nothing that was archived, hidden, locked or thrown away."""
        try:
            return [_taken(one) for one in answer["assets"]["items"] if one["type"] in KINDS and one["visibility"] == "timeline" and not one["isTrashed"]], bool(answer["assets"]["nextPage"])
        except (KeyError, TypeError) as exc:
            raise PhotoLibraryError("Immich answers differently than expected", problem=type(exc).__name__) from None

    def _all(self, asked: dict[str, Any], most_pages: int = MOST_PAGES) -> list[Taken]:
        found: list[Taken] = []
        for page in range(1, most_pages + 1):
            some, more = self._items(self._read("POST", "/search/metadata", body={"visibility": "timeline", "withExif": True, "size": 1000, "page": page} | asked))
            found += some
            if not more:
                break
        return found

    @staticmethod
    def _photo(one: Taken) -> dict[str, str]:
        """Only what is needed to show it: no name of a file, no exact place, no camera."""
        return {"id": one.id, "day": one.day, "place": one.place, "kind": one.kind}

    # --- albums. Only her owner's own ones, and nothing in here deletes one

    def _own_albums(self) -> list[dict[str, Any]]:
        try:
            return [{"id": one["id"], "name": one["albumName"], "count": one["assetCount"], "since": (one.get("startDate") or "")[:10], "until": (one.get("endDate") or "")[:10],
                     "shared": bool(one["shared"] or one["hasSharedLink"])} for one in self._read("GET", "/albums", query={"isOwned": "true"})]
        except (KeyError, TypeError) as exc:
            raise PhotoLibraryError("Immich answers differently than expected", problem=type(exc).__name__) from None

    def _album_called(self, name: str) -> dict[str, Any] | None:
        self._check_the_key(albums=True)
        albums = self._own_albums()
        fitting = closest([name], [one["name"] for one in albums])
        return next((one for one in albums if fitting and one["name"] == fitting), None)

    def albums(self) -> list[dict[str, Any]]:
        """The ones with the newest photos first. `shared`: others can see what is put into it."""
        self._check_the_key(albums=True)
        return sorted(self._own_albums(), key=lambda one: one["until"], reverse=True)

    def album(self, album: str) -> dict[str, Any] | None:
        self._check_the_key(albums=True)
        about = next((one for one in self._own_albums() if one["id"] == album), None)
        return about and about | {"photos": [self._photo(one) for one in self._all({"albumIds": [album]}, 2)][:MOST_IN_AN_ANSWER]}

    def new_album(self, name: str, photos: list[str]) -> dict[str, Any]:
        """Made empty and then filled, because only then Immich says which photos it has really taken."""
        self._check_the_key(albums=True)
        made = self._read("POST", "/albums", body={"albumName": name})
        try:
            added = self._move("PUT", made["id"], photos) or []
            return {"id": made["id"], "name": made["albumName"], "added": added}
        except (KeyError, TypeError) as exc:
            raise PhotoLibraryError("Immich answers differently than expected", problem=type(exc).__name__) from None

    def change_album(self, album: str, wish: dict[str, Any]) -> dict[str, Any] | None:
        """Another name, photos into it, photos out of it. What is taken out stays in the library. None: there is no such album of their own."""
        self._check_the_key(albums=True)
        about = next((one for one in self._own_albums() if one["id"] == album), None)
        if about is None:
            return None
        done: dict[str, Any] = {"id": album, "name": about["name"], "added": [], "removed": []}
        if "name" in wish and wish["name"] != about["name"]:
            if self._ask("PATCH", f"/albums/{album}", MOST_ANSWER_BYTES, body={"albumName": wish["name"]}, one=True) is None:
                return None
            done["name"] = wish["name"]
        for method, what, kind in (("PUT", "add", "added"), ("DELETE", "remove", "removed")):
            if what in wish:
                moved = self._move(method, album, wish[what])
                if moved is None:
                    return None
                done[kind] = moved
        return done

    def _move(self, method: str, album: str, photos: list[str]) -> list[str] | None:
        """Which ones it really was: a photo that was already in there does not count, so that taking it back does not take away too much."""
        answer = self._ask(method, f"/albums/{album}/assets", MOST_ANSWER_BYTES, body={"ids": photos}, one=True)
        if answer is None:
            return None
        try:
            return [one["id"] for one in json.loads(answer) if one["success"]]
        except (ValueError, KeyError, TypeError) as exc:
            raise PhotoLibraryError("Immich answers differently than expected", problem=type(exc).__name__) from None

    # --- trips that nobody has made an album of

    def trips(self) -> dict[str, Any]:
        self._check_the_key(albums=True)
        with ThreadPoolExecutor(2) as both:
            # Where home is can only be seen in all photos: whoever has sorted everything at home would otherwise live at the seaside.
            everything, in_no_album = both.submit(self._all, {}), both.submit(self._all, {"isNotInAlbum": True, "withExif": False})
            loose, found = {one.id for one in in_no_album.result()}, find(everything.result())
        open_ones = [(trip, photos) for trip in found if len(photos := tuple(one for one in trip.photos if one.id in loose)) >= max(LEAST_PHOTOS, len(trip.photos) / 2)]
        self._trips = time.monotonic(), {(trip.since, trip.until): photos for trip, photos in open_ones}
        return {"trips": [{"since": trip.since, "until": trip.until, "place": trip.where()[0], "kind": trip.where()[1], "count": len(photos),
                           "photos": [self._photo(one) for one in photos[::len(photos) // 4][:4]]} for trip, photos in open_ones[:MOST_TRIPS]],
                "more": max(0, len(open_ones) - MOST_TRIPS), "without_album": len(loose)}

    def trip(self, since: str, until: str) -> list[dict[str, str]] | None:
        when, known = self._trips
        if time.monotonic() - when > REMEMBER_TRIPS or (since, until) not in known:
            self.trips()
            known = self._trips[1]
        return [self._photo(one) for one in known[since, until][:MOST_IN_AN_ANSWER]] if (since, until) in known else None


def _taken(one: dict[str, Any]) -> Taken:
    where = one.get("exifInfo") or {}
    at = (where["latitude"], where["longitude"]) if isinstance(where.get("latitude"), int | float) and isinstance(where.get("longitude"), int | float) else None
    return Taken(one["id"], one["localDateTime"][:10], KINDS[one["type"]], where.get("city") or "", where.get("state") or "", where.get("country") or "", at, bool(where.get("model")))
