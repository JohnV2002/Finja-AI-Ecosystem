"""
======================================================================
                         jcrypto (Crypto Contract)
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  jcrypto / _format.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 0.7.0
  Description: Shared wire-format constants and helpers for versioned blobs.

  New in v0.1.0:
    - Magic bytes, suite IDs, length-prefixed context and base64url text form

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License.

======================================================================
"""

from __future__ import annotations

import base64
import struct

from .errors import FormatError, PolicyError

FORMAT_VERSION = 1

MAGIC_DATA = b"JC"  # encrypted payloads (envelope, hybrid seal)
MAGIC_KEY = b"JK"  # serialized asymmetric keys
MAGIC_SIG = b"JG"  # signatures

SUITE_ENVELOPE_AES256GCM = 0x01  # DEK AES-256-GCM, wrapped by KEK with AES-256-GCM
SUITE_HYBRID_X25519_MLKEM768 = 0x10  # X25519 + ML-KEM-768, HKDF-SHA-384, AES-256-GCM
SUITE_SIG_ED25519_MLDSA65 = 0x20  # Ed25519 + ML-DSA-65, both must verify

KIND_KEM_PRIVATE = 0x10
KIND_KEM_PUBLIC = 0x11
KIND_SIG_PRIVATE = 0x20
KIND_SIG_PUBLIC = 0x21

TEXT_PREFIX = "jc1."
KEY_TEXT_PREFIX = "jck1."
SIG_TEXT_PREFIX = "jcs1."

MAX_CONTEXT_BYTES = 4096
MAX_PLAINTEXT_BYTES = 64 * 1024 * 1024


def as_bytes(value: bytes | bytearray | memoryview | str, *, field: str) -> bytes:
    if isinstance(value, str):
        return value.encode("utf-8")
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value)
    raise PolicyError(f"{field} must be bytes or str.")


def context_bytes(context: bytes | str) -> bytes:
    """Length-prefixed context so that different contexts can never collide."""
    data = as_bytes(context, field="context")
    if len(data) > MAX_CONTEXT_BYTES:
        raise PolicyError("Context is too long.")
    return struct.pack(">I", len(data)) + data


def check_plaintext(data: bytes) -> None:
    if len(data) > MAX_PLAINTEXT_BYTES:
        raise PolicyError("Plaintext exceeds the in-memory limit; split or stream it.")


def header(magic: bytes, suite: int) -> bytes:
    return magic + bytes((FORMAT_VERSION, suite))


def expect_header(blob: bytes, magic: bytes, suite: int) -> None:
    if len(blob) < 4 or blob[:2] != magic:
        raise FormatError()
    if blob[2] != FORMAT_VERSION:
        raise FormatError("Unsupported jcrypto format version.")
    if blob[3] != suite:
        raise FormatError("Unsupported jcrypto suite.")


def to_text(prefix: str, blob: bytes) -> str:
    return prefix + base64.urlsafe_b64encode(blob).rstrip(b"=").decode("ascii")


def from_text(prefix: str, text: str) -> bytes:
    if not isinstance(text, str) or not text.startswith(prefix):
        raise FormatError()
    body = text[len(prefix):]
    try:
        return base64.urlsafe_b64decode(body + "=" * (-len(body) % 4))
    except (ValueError, TypeError) as exc:
        raise FormatError() from exc
