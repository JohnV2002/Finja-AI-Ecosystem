"""
======================================================================
                         jcrypto (Crypto Contract)
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  jcrypto / mac.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 0.8.0
  Description: Keyed integrity, blind indexes and approved digests.

  New in v0.1.0:
    - HMAC-SHA-384 with context, constant-time verify, blind_index, digest

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License.

======================================================================
"""

from __future__ import annotations

import hashlib
import hmac
import unicodedata

from . import _format as f
from .errors import KeyMaterialError, PolicyError

MIN_KEY_BYTES = 32
APPROVED_DIGESTS = frozenset({"sha256", "sha384", "sha512", "sha3_256", "sha3_384", "sha3_512", "blake2b"})


def _key(key: object) -> bytes:
    if not isinstance(key, (bytes, bytearray)) or len(key) < MIN_KEY_BYTES:
        raise KeyMaterialError("MAC keys must be at least 32 bytes.")
    return bytes(key)


def mac(key: bytes, message: bytes | str, *, context: bytes | str = b"") -> bytes:
    """HMAC-SHA-384 over the length-prefixed context and the message."""
    data = f.context_bytes(context) + f.as_bytes(message, field="message")
    return hmac.new(_key(key), data, hashlib.sha384).digest()


def verify_mac(key: bytes, message: bytes | str, tag: bytes, *, context: bytes | str = b"") -> bool:
    if not isinstance(tag, (bytes, bytearray)):
        return False
    return hmac.compare_digest(mac(key, message, context=context), bytes(tag))


def blind_index(key: bytes, value: str, *, context: str, normalize: bool = True) -> str:
    """Deterministic lookup token for an encrypted column (e.g. find a customer by e-mail).

    Equal inputs give equal tokens, so it reveals equality within one context.
    Use a dedicated key per index and never reuse it for encryption.
    """
    if not context:
        raise PolicyError("blind_index needs a context such as 'customers.email'.")
    if not isinstance(value, str):
        raise PolicyError("blind_index value must be a string.")
    if normalize:
        value = unicodedata.normalize("NFKC", value).strip().casefold()
    return mac(key, value, context="blind-index:" + context)[:32].hex()


def digest(data: bytes | str, algorithm: str = "sha384") -> bytes:
    """Unkeyed integrity digest. MD5 and SHA-1 are rejected on purpose."""
    if algorithm not in APPROVED_DIGESTS:
        raise PolicyError(f"Digest '{algorithm}' is not approved by the Crypto Contract.")
    return hashlib.new(algorithm, f.as_bytes(data, field="data")).digest()
