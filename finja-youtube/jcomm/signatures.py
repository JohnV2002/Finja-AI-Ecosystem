"""
======================================================================
                        Communication Contract
======================================================================

  Project: Finja - Twitch Interactivity Suite
  Module:  jcomm / signatures.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 2.0.0
  Description: Signed requests (rule C3): HTTP Message Signatures
               (RFC 9421, hmac-sha256) with Content-Digest (RFC 9530).

  New in v0.2.0:
    - jcomm-v1 profile: fixed components, created + nonce + keyid,
      strict parsing, constant-time checks, replay registration last

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License.

======================================================================
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
import time
from collections.abc import Callable, Mapping
from urllib.parse import urlsplit

from .errors import Refusal
from .replay import ReplayCache

# The jcomm-v1 profile of RFC 9421. Every implementation (Python, Java, JS)
# produces exactly this layout, so the receiver can parse it strictly.
LABEL = "jcomm"
TAG = "jcomm-v1"
ALG = "hmac-sha256"
COMPONENTS = ('"@method"', '"@path"', '"@query"', '"content-digest"')
MIN_KEY_BYTES = 32
SERVICE_ID = re.compile(r"^[a-z][a-z0-9-]{1,62}$")
_INPUT = re.compile(
    r'^jcomm=\("@method" "@path" "@query" "content-digest"\)'
    r';created=(?P<created>\d{1,12})'
    # crypto-contract: allow CC-CIPH-003 parser pattern for the received nonce, not a fixed nonce
    r';nonce="(?P<nonce>[A-Za-z0-9_-]{22,64})"'
    r';keyid="(?P<keyid>[a-z][a-z0-9-]{1,62})"'
    r';alg="hmac-sha256";tag="jcomm-v1"$'
)
_SIGNATURE = re.compile(r"^jcomm=:(?P<sig>[A-Za-z0-9+/]{43}=):$")
_DIGEST = re.compile(r"^sha-256=:[A-Za-z0-9+/]{43}=:$")

KeyLookup = Mapping[str, bytes] | Callable[[str], bytes | None]


def content_digest(body: bytes) -> str:
    """RFC 9530 Content-Digest value for the exact body bytes."""
    return "sha-256=:" + base64.b64encode(hashlib.sha256(body).digest()).decode("ascii") + ":"


def split_target(target: str) -> tuple[str, str]:
    """Return the RFC 9421 @path and @query values for a URL or an origin-form target."""
    parts = urlsplit(target)
    path = parts.path or "/"
    if not path.startswith("/"):
        raise ValueError("request target must be an absolute path or URL")
    return path, "?" + parts.query


def _ascii(value: str, field: str) -> str:
    if not value.isascii() or any(ch in value for ch in "\r\n"):
        raise ValueError(f"{field} must be ASCII without line breaks")
    return value


def _params(created: int, nonce: str, keyid: str) -> str:
    return (f"({' '.join(COMPONENTS)});created={created};nonce=\"{nonce}\";"
            f"keyid=\"{keyid}\";alg=\"{ALG}\";tag=\"{TAG}\"")


def signature_base(method: str, path: str, query: str, digest: str, params: str) -> bytes:
    """The RFC 9421 signature base for the jcomm-v1 component list."""
    lines = (
        f'"@method": {_ascii(method.upper(), "method")}',
        f'"@path": {_ascii(path, "path")}',
        f'"@query": {_ascii(query, "query")}',
        f'"content-digest": {digest}',
        f'"@signature-params": {params}',
    )
    return "\n".join(lines).encode("ascii")


def _check_key(key: object) -> bytes:
    if not isinstance(key, (bytes, bytearray)) or len(key) < MIN_KEY_BYTES:
        raise ValueError(f"jcomm keys must be at least {MIN_KEY_BYTES} bytes")
    return bytes(key)


def sign_request(method: str, target: str, body: bytes, *, key_id: str, key: bytes,
                 now: float | None = None, nonce: str | None = None) -> dict[str, str]:
    """Headers that sign one request. Send them together with exactly ``body``.

    ``key_id`` names the calling service; ``key`` is that caller's key for this
    receiver. ``nonce`` is for test vectors only; production uses OS randomness.
    """
    if not SERVICE_ID.fullmatch(key_id):
        raise ValueError("key_id must be a service id such as 'msr-velocity'")
    secret = _check_key(key)
    path, query = split_target(target)
    created = int(time.time() if now is None else now)
    nonce = secrets.token_urlsafe(16) if nonce is None else nonce
    if not re.fullmatch(r"[A-Za-z0-9_-]{22,64}", nonce):
        raise ValueError("nonce must be 22-64 base64url characters")
    digest = content_digest(body)
    params = _params(created, nonce, key_id)
    tag = hmac.new(secret, signature_base(method, path, query, digest, params), hashlib.sha256).digest()
    return {
        "Content-Digest": digest,
        "Signature-Input": f"{LABEL}={params}",
        "Signature": f"{LABEL}=:{base64.b64encode(tag).decode('ascii')}:",
    }


def _header(headers: Mapping[str, str], name: str) -> str | None:
    wanted = name.lower()
    found = [value for key, value in headers.items() if key.lower() == wanted]
    if len(found) != 1:  # missing or repeated: both refused
        return None
    return str(found[0]).strip()


def _lookup(keys: KeyLookup, keyid: str) -> bytes | None:
    key = keys(keyid) if callable(keys) else keys.get(keyid)
    if key is None:
        return None
    return _check_key(key)


def verify_request(method: str, target: str, headers: Mapping[str, str], body: bytes, *,
                   keys: KeyLookup, replay: ReplayCache, max_bytes: int | None = None,
                   now: float | None = None) -> str:
    """Check one signed request and return the caller's service id.

    Raises :class:`Refusal`. The order matters: size, format, time, key,
    digest, signature, and only then the replay cache, so unauthenticated
    traffic can never fill it. The time window is the replay cache's window.
    """
    if max_bytes is not None and len(body) > max_bytes:
        raise Refusal("too-large")
    raw_input = _header(headers, "Signature-Input")
    raw_signature = _header(headers, "Signature")
    raw_digest = _header(headers, "Content-Digest")
    if raw_input is None or raw_signature is None or raw_digest is None:
        raise Refusal("unsigned")
    parsed = _INPUT.fullmatch(raw_input)
    signature = _SIGNATURE.fullmatch(raw_signature)
    if parsed is None or signature is None or not _DIGEST.fullmatch(raw_digest):
        raise Refusal("bad-signature", "malformed signature headers")
    current = time.time() if now is None else now
    created = int(parsed["created"])
    if abs(current - created) > replay.window:
        raise Refusal("expired")
    keyid = parsed["keyid"]
    key = _lookup(keys, keyid)
    if key is None:
        raise Refusal("unknown-caller")
    if not hmac.compare_digest(raw_digest, content_digest(body)):
        raise Refusal("bad-digest")
    try:
        path, query = split_target(target)
        base = signature_base(method, path, query, raw_digest, raw_input[len(LABEL) + 1:])
    except ValueError:
        raise Refusal("bad-signature", "request target is not ASCII") from None
    expected = hmac.new(key, base, hashlib.sha256).digest()
    if not hmac.compare_digest(expected, base64.b64decode(signature["sig"])):
        raise Refusal("bad-signature")
    replay.register(keyid, parsed["nonce"], created, current)
    return keyid
