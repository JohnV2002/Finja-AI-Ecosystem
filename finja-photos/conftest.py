"""
Project: Finja - Twitch Interactivity Suite
Module: finja-photos / conftest.py
Author: J. Apps (JohnV2002 / Sodakiller1)
Version: 1.1.0
Description: An invented Immich that really listens on this machine and writes down what it was asked.
New in v1.0.0: First version.
Copyright (c) 2026 J. Apps - Licensed under the MIT License.
"""
import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import pytest

from immich import Library

KEY = "invented-key"
ALBUM, NEW_ALBUM = "a0000000-0000-4000-8000-000000000001", "a0000000-0000-4000-8000-000000000002"
JPEG = b"\xff\xd8\xff" + b"j" * 50
WEBP = b"RIFF\x00\x00\x00\x00WEBP" + b"w" * 50


def photo(number, day="2024-07-03", **more):
    """As Immich describes one, with everything that must not go on."""
    return {"id": f"00000000-0000-4000-8000-{number:012d}", "type": "IMAGE", "visibility": "timeline", "isTrashed": False,
            "localDateTime": f"{day}T23:30:00.000Z", "originalFileName": "secret-name.jpg", "originalPath": "/data/secret-name.jpg",
            "exifInfo": {"city": "Split", "country": "Croatia", "latitude": 43.5, "longitude": 16.4, "model": "Phone"}, **more}


class FakeImmich:
    def __init__(self):
        self.asked, self.photos, self.status, self.raw = [], [photo(1), photo(2)], 200, None
        self.rights = ["person.read", "asset.view", "asset.read", "album.read", "album.create", "album.update", "albumAsset.create", "albumAsset.delete"]
        self.albums = {ALBUM: {"id": ALBUM, "albumName": "Kroatien 2024", "assets": [photo(1)["id"]], "startDate": "2024-07-03T10:00:00Z", "endDate": "2024-07-09T10:00:00Z", "shared": False, "hasSharedLink": False}}
        self.pictures = {"thumbnail": WEBP, "preview": JPEG}
        self.people = [{"id": "p1", "name": "Lisa Müller", "isHidden": False}, {"id": "p2", "name": "Lisa", "isHidden": False}, {"id": "p3", "name": "Hidden", "isHidden": True}]
        self.places = {"city": ["Köln", "Frankfurt am Main", "Split", ""], "country": ["Croatia", "Germany"], "state": ["Bavaria"]}

    def answer(self, method, path, query, body):
        if path == "/api/api-keys/me":
            return {"name": "finja-photos", "permissions": self.rights}
        if self.raw is not None:
            return self.raw
        if path in ("/api/search/smart", "/api/search/metadata"):
            fitting = self.photos
            if (body or {}).get("isNotInAlbum"):
                fitting = [one for one in fitting if not any(one["id"] in album["assets"] for album in self.albums.values())]
            if "albumIds" in (body or {}):
                fitting = [one for one in fitting if one["id"] in self.albums[body["albumIds"][0]]["assets"]]
            size, page = body["size"], body.get("page", 1)
            more = str(page + 1) if len(fitting) > size * page and "page" in body else None
            return {"assets": {"items": fitting[size * (page - 1):size * page] if "page" in body else fitting, "count": 0, "nextPage": more, "nextCursor": None}}
        if path.startswith("/api/albums"):
            return self.album(method, path.removeprefix("/api/albums").split("/")[1:], query, body)
        if path == "/api/search/person":
            return [one for one in self.people if query["name"].casefold() in one["name"].casefold()]
        if path == "/api/search/suggestions":
            return self.places[query["type"]]
        if path.endswith("/thumbnail"):
            return self.pictures.get(query["size"])
        raise AssertionError(f"nobody may ask for {method} {path}")


    def album(self, method, parts, query, body):
        """Immich itself: an album of somebody else is "not found", and a photo that is already in there is no success."""
        if not parts and method == "GET":
            assert query == {"isOwned": "true"}
            return [{**one, "assets": None, "assetCount": len(one["assets"])} for one in self.albums.values()]
        if not parts and method == "POST":
            new = {"id": NEW_ALBUM, "albumName": body["albumName"], "assets": [], "shared": False, "hasSharedLink": False}
            self.albums[NEW_ALBUM] = new
            return {**new, "assetCount": 0}
        if (one := self.albums.get(parts[0])) is None:
            return None
        if method == "PATCH" and len(parts) == 1:
            one["albumName"] = body["albumName"]
            return one
        if parts[1:] == ["assets"] and method in ("PUT", "DELETE"):
            there = {number: number in one["assets"] for number in body["ids"]}
            one["assets"] = [number for number in one["assets"] if number not in body["ids"]] if method == "DELETE" else one["assets"] + [number for number, known in there.items() if not known]
            return [{"id": number, "success": known is (method == "DELETE")} for number, known in there.items()]
        raise AssertionError(f"nobody may ask for {method} {parts}")


@pytest.fixture
def immich():
    fake = FakeImmich()

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def _do(self):
            parts = urlsplit(self.path)
            query = {name: values[0] for name, values in parse_qs(parts.query).items()}
            raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            body = json.loads(raw) if raw else None
            if parts.path != "/api/api-keys/me":
                fake.asked.append((self.command, parts.path, query, body, self.headers.get("x-api-key")))
            answer = fake.answer(self.command, parts.path, query, body)
            data = answer if isinstance(answer, bytes) else json.dumps(answer).encode()
            self.send_response(400 if answer is None else 201 if (self.command, parts.path, fake.status) == ("POST", "/api/albums", 200) else fake.status)
            self.send_header("Content-Type", "text/html")  # never to be believed
            self.send_header("Content-Length", str(len(data)))
            if fake.status == 302:
                self.send_header("Location", "/api/assets/x/original")
            self.end_headers()
            self.wfile.write(data)

        do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = _do

        def log_message(self, *_args):
            """Quiet."""

    class Server(ThreadingHTTPServer):
        address_family = socket.getaddrinfo("localhost", None)[0][0]  # otherwise every request first tries the other one

        def handle_error(self, *_args):
            """Whoever has heard enough hangs up. That is what some tests are about."""

    server = Server(("localhost", 0), Handler)
    threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
    fake.address = f"http://localhost:{server.server_port}"  # a name without a dot, like a container
    yield fake
    server.shutdown()
    server.server_close()


@pytest.fixture
def library(immich):
    return Library(immich.address, KEY)
