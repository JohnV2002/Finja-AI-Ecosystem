"""
======================================================================
                         jcrypto (Crypto Contract)
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  jcrypto / keys.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 0.4.0
  Description: Key-encryption-key sources for envelope encryption.

  New in v0.1.0:
    - KeySource protocol, static source and transitional environment source

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License.

======================================================================
"""

from __future__ import annotations

import base64
import os
import re
from collections.abc import Mapping
from typing import Protocol, runtime_checkable

from .errors import KeyMaterialError, KeyNotFoundError

KEK_BYTES = 32
KEY_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
ENV_PREFIX = "JCRYPTO_KEK_"
ENV_CURRENT = "JCRYPTO_KEK_CURRENT"


@runtime_checkable
class KeySource(Protocol):
    """Supplies 32-byte key-encryption keys by ID.

    Phase 1 ships the static and environment sources. The trust-tier key
    server (OpenBao) becomes another implementation of this protocol, so
    callers do not change when keys move off the host.
    """

    def current_key_id(self) -> str: ...

    def get_key(self, key_id: str) -> bytes: ...


def new_key() -> bytes:
    """Fresh 256-bit key from the operating system CSPRNG."""
    return os.urandom(KEK_BYTES)


def encode_key(key: bytes) -> str:
    _check_key(key)
    return base64.urlsafe_b64encode(key).rstrip(b"=").decode("ascii")


def decode_key(text: str) -> bytes:
    try:
        key = base64.urlsafe_b64decode(text.strip() + "=" * (-len(text.strip()) % 4))
    except (ValueError, TypeError, AttributeError) as exc:
        raise KeyMaterialError() from exc
    _check_key(key)
    return key


def _check_key(key: object) -> None:
    if not isinstance(key, (bytes, bytearray)) or len(key) != KEK_BYTES:
        raise KeyMaterialError("A key-encryption key must be exactly 32 bytes.")


def _check_key_id(key_id: object) -> str:
    if not isinstance(key_id, str) or not KEY_ID_PATTERN.match(key_id):
        raise KeyMaterialError("Key IDs use 1-32 characters: a-z, 0-9 and '-'.")
    return key_id


class StaticKeySource:
    """In-memory key ring. Older keys stay readable; new data uses ``current``."""

    def __init__(self, keys: Mapping[str, bytes], current: str) -> None:
        if not keys:
            raise KeyMaterialError("At least one key is required.")
        ring: dict[str, bytes] = {}
        for key_id, key in keys.items():
            _check_key(key)
            ring[_check_key_id(key_id)] = bytes(key)
        if _check_key_id(current) not in ring:
            raise KeyNotFoundError("The current key ID is not in the key ring.")
        self._keys = ring
        self._current = current

    @classmethod
    def generate(cls, key_id: str = "k1") -> StaticKeySource:
        return cls({key_id: new_key()}, key_id)

    def current_key_id(self) -> str:
        return self._current

    def get_key(self, key_id: str) -> bytes:
        try:
            return self._keys[key_id]
        except KeyError:
            raise KeyNotFoundError() from None

    def key_ids(self) -> list[str]:
        return sorted(self._keys)

    def __repr__(self) -> str:  # never show key material
        return f"{type(self).__name__}(keys={self.key_ids()!r}, current={self._current!r})"


class EnvKeySource(StaticKeySource):
    """Transitional source until the trust tier exists.

    ``JCRYPTO_KEK_<ID>=<base64url key>`` defines keys (``<ID>`` upper case,
    ``_`` for ``-``), ``JCRYPTO_KEK_CURRENT=<id>`` selects the key for new data.
    """

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None, *, prefix: str = ENV_PREFIX) -> EnvKeySource:
        env = os.environ if environ is None else environ
        keys: dict[str, bytes] = {}
        for name, value in env.items():
            if not name.startswith(prefix) or name == ENV_CURRENT:
                continue
            key_id = name[len(prefix):].lower().replace("_", "-")
            keys[key_id] = decode_key(value)
        current = env.get(ENV_CURRENT, "").strip().lower()
        if not keys or not current:
            raise KeyMaterialError(f"Set {prefix}<ID> and {ENV_CURRENT}.")
        return cls(keys, current)
