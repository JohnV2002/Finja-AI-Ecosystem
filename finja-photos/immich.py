"""
Project: Finja - Twitch Interactivity Suite
Module: finja-photos / immich.py
Author: J. Apps (JohnV2002 / Sodakiller1)
Version: 1.0.1
Description: Everything this service can do with the photo library: search, and fetch a small
    copy of one picture. There is no way in here to change, delete or fetch an original.
New in v1.0.1: Small copies are really small, whatever size Immich is set to, and the first search
    after a break may take its time.
Copyright (c) 2026 J. Apps - Licensed under the MIT License.
"""
from __future__ import annotations

import io
import json
import re
import time
import unicodedata
from datetime import date, timedelta
from typing import Any
from urllib.parse import urlsplit

import requests
from PIL import Image
from requests.adapters import HTTPAdapter

from core.exceptions import PhotoLibraryError, PhotosSettingsError

SIZES = {"small": "thumbnail", "large": "preview"}  # Immich has made both itself; "fullsize" would be the original
RIGHTS = {"asset.read", "asset.view", "person.read"}  # what the key may do: exactly this, not less and above all not more
KINDS = {"IMAGE": "photo", "VIDEO": "video"}
MOST_PICTURE_BYTES = 6_000_000
MOST_ANSWER_BYTES = 8_000_000
SECONDS = (3, 20)
SECONDS_BY_LOOKS = (3, 50)  # after a break Immich loads its model from the disk first: 39 seconds were measured
SMALL_PIXELS, SMALL_BYTES, MOST_PIXELS = 400, 40_000, 40_000_000
AT_ONCE = 12
CHECK_AGAIN = 3600  # seconds
USUAL_LIMIT = 48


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
        self._checked = 0.0

    def _ask(self, method: str, path: str, most: int, *, query: dict[str, str] | None = None, body: dict[str, Any] | None = None,
             seconds: tuple[int, int] = SECONDS) -> bytes | None:
        """None: there is no such thing, or this key must not see it (Immich makes no difference)."""
        try:
            with self._session.request(method, f"{self._address}/api{path}", params=query, json=body, timeout=seconds,
                                       allow_redirects=False, stream=True) as answer:
                if answer.status_code in (401, 403):
                    raise PhotosSettingsError(f"Immich answers HTTP {answer.status_code}: the key is not valid, or a permission is missing")
                if answer.status_code in (400, 404) and method == "GET":
                    return None
                if answer.status_code != 200:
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

    def _check_the_key(self) -> None:
        """A key that may delete is refused here, even though nothing in here would ever delete."""
        if self._checked and time.monotonic() - self._checked < CHECK_AGAIN:
            return
        has = set((self._read("GET", "/api-keys/me") or {}).get("permissions", ()))
        if has != RIGHTS:
            raise PhotosSettingsError(f"The key for Immich is not configured as agreed. Too much: {sorted(has - RIGHTS)}, missing: {sorted(RIGHTS - has)}")
        self._checked = time.monotonic()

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
        try:
            photos = [self._photo(one) for one in answer["assets"]["items"] if one["type"] in KINDS and one["visibility"] == "timeline" and not one["isTrashed"]]
        except (KeyError, TypeError) as exc:
            raise PhotoLibraryError("Immich answers differently than expected", problem=type(exc).__name__) from None
        return {"photos": [one for one in photos if first <= one["day"] <= last][:limit], "people": [one["name"] for one in people],
                "place": next(iter(place.values()), ""), "unknown": unknown}

    @staticmethod
    def _photo(one: dict[str, Any]) -> dict[str, str]:
        """Only what is needed to show it: no name of a file, no exact place, no camera."""
        where = one.get("exifInfo") or {}
        return {"id": one["id"], "day": one["localDateTime"][:10], "place": where.get("city") or where.get("state") or where.get("country") or "", "kind": KINDS[one["type"]]}
