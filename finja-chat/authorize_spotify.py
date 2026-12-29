"""
Project: Finja - Twitch Interactivity Suite
Module: finja-chat / authorize_spotify.py
Author: J. Apps (JohnV2002 / Sodakiller1)
Version: 2.7.1
Description: One-time Spotify login for song requests; the token goes straight into OpenBao.
New in v2.7.0: First version. Neither the pasted address nor the token is shown or stored elsewhere.
Copyright (c) 2026 J. Apps - Licensed under the MIT License.
"""
import getpass
import secrets
import sys
from typing import Callable

from spotipy.oauth2 import SpotifyOAuth, SpotifyOauthError

import spotify_request_server_env as server
from core.exceptions import AppError, SpotifyNotConfiguredError


def authorize(ask: Callable[[str], str] = getpass.getpass) -> None:
    """Send the owner to Spotify, check the answer belongs to this login and store the token."""
    auth = server.sp.auth_manager
    server.vault.load_record()  # the version the new token replaces
    state = secrets.token_urlsafe(24)
    sys.stdout.write(f"\nOpen this address and allow access:\n\n{auth.get_authorize_url(state=state)}\n\n")
    answer = ask("Paste the address of the page you land on (stays invisible): ").strip()
    try:
        returned, code = SpotifyOAuth.parse_auth_response_url(answer)
        if not code or not returned or not secrets.compare_digest(returned, state):
            raise SpotifyNotConfiguredError("The pasted address does not belong to this login", setting="spotify")
        auth.get_access_token(code, as_dict=False, check_cache=False)
    except SpotifyOauthError as exc:
        # Only the error's type: its text can repeat what was pasted.
        raise SpotifyNotConfiguredError("Spotify refused the login", setting="spotify",
                                        reason=type(exc).__name__) from None


def main() -> int:
    try:
        authorize()
    except AppError as error:
        sys.stderr.write(f"{error.code}: {error}\n")
        return 1
    sys.stdout.write("Done: the token is in OpenBao, song requests work now.\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
