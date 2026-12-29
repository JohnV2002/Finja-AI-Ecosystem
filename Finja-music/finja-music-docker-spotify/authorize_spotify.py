"""
Project: Finja - Twitch Interactivity Suite
Module: finja-music-docker-spotify / authorize_spotify.py
Author: J. Apps (JohnV2002 / Sodakiller1)
Version: 1.7.0
Description: Links the Spotify account whose music Finja listens to; the login goes straight into OpenBao.
New in 1.5.0: First version. Neither the pasted address nor the token is shown or stored elsewhere.
Copyright (c) 2026 J. Apps - Licensed under the MIT License.

Usage: docker exec -it finja-musik-api python authorize_spotify.py
"""
import getpass
import os
import secrets
import sys
from typing import Callable
from urllib.parse import parse_qs, urlencode, urlsplit

import requests

from core.exceptions import AppError, SpotifyReauthorizationRequiredError
from core.openbao import MusicVault

SCOPES = "user-read-currently-playing user-read-playback-state"
AUTHORIZE_URL = "https://accounts.spotify.com/authorize"
ACCOUNTS_API = "https://accounts.spotify.com/api/token"
KEYS = ("SPOTIFY_CLIENT_ID", "SPOTIFY_CLIENT_SECRET", "SPOTIFY_REDIRECT_URI")


def refused(message: str, **context) -> SpotifyReauthorizationRequiredError:
    return SpotifyReauthorizationRequiredError(message, reason="login_failed", **context)


def exchange(code: str, settings: dict) -> str:
    """The refresh token for a one-time code."""
    try:
        answer = requests.post(ACCOUNTS_API, auth=(settings[KEYS[0]], settings[KEYS[1]]), timeout=15, data={
            "grant_type": "authorization_code", "code": code, "redirect_uri": settings[KEYS[2]]})
        body = answer.json() if answer.status_code == 200 else {}
    except (OSError, ValueError):
        raise refused("Spotify could not be reached") from None
    if not body.get("refresh_token"):
        raise refused("Spotify refused the login", status_code=answer.status_code)
    return body["refresh_token"]


def authorize(vault: MusicVault, ask: Callable[[str], str] = getpass.getpass) -> None:
    """Send the owner to Spotify, check the answer belongs to this login and store it."""
    settings = vault.settings()
    if not all(settings.get(key) for key in KEYS):
        raise refused("SPOTIFY_CLIENT_ID, SPOTIFY_CLIENT_SECRET or SPOTIFY_REDIRECT_URI is missing in OpenBao")
    vault.load_login()  # the version the new login replaces
    state = secrets.token_urlsafe(24)
    # show_dialog: Spotify shows which account is signed in, so another one can be chosen.
    query = urlencode({"client_id": settings[KEYS[0]], "response_type": "code", "redirect_uri": settings[KEYS[2]],
                       "scope": SCOPES, "state": state, "show_dialog": "true"})
    sys.stdout.write("\nOpen this address, check that it is YOUR account and allow access:\n\n"
                     f"{AUTHORIZE_URL}?{query}\n\n")
    answer = parse_qs(urlsplit(ask("Paste the complete address of the page you land on (stays invisible): ").strip()).query)
    code, returned = (answer.get(name, [""])[0] for name in ("code", "state"))
    if not code or not secrets.compare_digest(returned.encode(), state.encode()):
        raise refused("The pasted address does not belong to this login")
    vault.save_login(exchange(code, settings))


def main() -> int:
    try:
        authorize(MusicVault(os.getenv("FINJA_MUSIC_BAO_DIR", "/run/secrets/finja-musik-api")))
    except AppError as error:
        sys.stderr.write(f"{error.code}: {error}\n")
        return 1
    sys.stdout.write("Done: the login is in OpenBao, Finja hears the music within a minute.\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
