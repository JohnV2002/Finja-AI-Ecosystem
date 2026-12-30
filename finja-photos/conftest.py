"""
Project: Finja - Twitch Interactivity Suite
Module: finja-photos / conftest.py
Author: J. Apps (JohnV2002 / Sodakiller1)
Version: 1.0.1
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
        self.rights = ["person.read", "asset.view", "asset.read"]
        self.pictures = {"thumbnail": WEBP, "preview": JPEG}
        self.people = [{"id": "p1", "name": "Lisa Müller", "isHidden": False}, {"id": "p2", "name": "Lisa", "isHidden": False}, {"id": "p3", "name": "Hidden", "isHidden": True}]
        self.places = {"city": ["Köln", "Frankfurt am Main", "Split", ""], "country": ["Croatia", "Germany"], "state": ["Bavaria"]}

    def answer(self, method, path, query, body):
        if path == "/api/api-keys/me":
            return {"name": "finja-photos", "permissions": self.rights}
        if self.raw is not None:
            return self.raw
        if path in ("/api/search/smart", "/api/search/metadata"):
            return {"assets": {"items": self.photos, "count": len(self.photos), "nextPage": None, "nextCursor": None}}
        if path == "/api/search/person":
            return [one for one in self.people if query["name"].casefold() in one["name"].casefold()]
        if path == "/api/search/suggestions":
            return self.places[query["type"]]
        if path.endswith("/thumbnail"):
            return self.pictures.get(query["size"])
        raise AssertionError(f"nobody may ask for {method} {path}")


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
            self.send_response(400 if answer is None else fake.status)
            self.send_header("Content-Type", "text/html")  # never to be believed
            self.send_header("Content-Length", str(len(data)))
            if fake.status == 302:
                self.send_header("Location", "/api/assets/x/original")
            self.end_headers()
            self.wfile.write(data)

        do_GET = do_POST = _do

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
