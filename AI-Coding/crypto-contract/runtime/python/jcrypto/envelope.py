"""
======================================================================
                         jcrypto (Crypto Contract)
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  jcrypto / envelope.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 0.1.0
  Description: Envelope encryption with per-message data keys and KEK rotation.

  New in v0.1.0:
    - Versioned AES-256-GCM envelope, context binding, text form and rewrap

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License.

======================================================================
"""

from __future__ import annotations

import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from . import _format as f
from .errors import DecryptionError, FormatError
from .keys import KeySource

# Wire format v1 (all lengths fixed except the key ID):
#   "JC" | version | suite | kid_len | kid | wrap_nonce(12) | wrapped_dek(48) | nonce(12) | ciphertext+tag
#
# Data AAD = header(magic, version, suite) + context. It deliberately excludes
# the key ID and wrapped DEK so that rotating the KEK (rewrap) does not touch
# the ciphertext. Wrap AAD = header + key ID + context binds the DEK to its KEK.
# Swapping a wrapped DEK yields a different DEK and the data tag fails.
#
# Every message gets a fresh DEK, so the data nonce is never reused under one
# key. Wrap nonces are random under the KEK: rotate a KEK well before 2**32
# encryptions (key rotation policy defaults to 90 days).

NONCE_BYTES = 12
DEK_BYTES = 32
WRAPPED_DEK_BYTES = DEK_BYTES + 16
_HEAD = f.header(f.MAGIC_DATA, f.SUITE_ENVELOPE_AES256GCM)


def _wrap_aad(key_id: bytes, context: bytes) -> bytes:
    return _HEAD + bytes((len(key_id),)) + key_id + context


def _parse(blob: bytes) -> tuple[str, bytes, bytes, bytes, bytes]:
    if not isinstance(blob, (bytes, bytearray, memoryview)):
        raise FormatError()
    blob = bytes(blob)
    f.expect_header(blob, f.MAGIC_DATA, f.SUITE_ENVELOPE_AES256GCM)
    if len(blob) < 5:
        raise FormatError()
    kid_len = blob[4]
    start = 5 + kid_len
    minimum = start + NONCE_BYTES + WRAPPED_DEK_BYTES + NONCE_BYTES + 16
    if kid_len == 0 or len(blob) < minimum:
        raise FormatError()
    try:
        key_id = blob[5:start].decode("ascii")
    except UnicodeDecodeError as exc:
        raise FormatError() from exc
    wrap_nonce = blob[start:start + NONCE_BYTES]
    wrapped = blob[start + NONCE_BYTES:start + NONCE_BYTES + WRAPPED_DEK_BYTES]
    nonce_at = start + NONCE_BYTES + WRAPPED_DEK_BYTES
    nonce = blob[nonce_at:nonce_at + NONCE_BYTES]
    ciphertext = blob[nonce_at + NONCE_BYTES:]
    return key_id, wrap_nonce, wrapped, nonce, ciphertext


def _assemble(key_id: str, wrap_nonce: bytes, wrapped: bytes, nonce: bytes, ciphertext: bytes) -> bytes:
    kid = key_id.encode("ascii")
    return _HEAD + bytes((len(kid),)) + kid + wrap_nonce + wrapped + nonce + ciphertext


def _unwrap_dek(key_id: str, wrap_nonce: bytes, wrapped: bytes, keys: KeySource, ctx: bytes) -> bytes:
    kek = keys.get_key(key_id)
    try:
        return AESGCM(kek).decrypt(wrap_nonce, wrapped, _wrap_aad(key_id.encode("ascii"), ctx))
    except InvalidTag:
        raise DecryptionError() from None


def _wrap_dek(dek: bytes, keys: KeySource, ctx: bytes) -> tuple[str, bytes, bytes]:
    key_id = keys.current_key_id()
    wrap_nonce = os.urandom(NONCE_BYTES)
    wrapped = AESGCM(keys.get_key(key_id)).encrypt(wrap_nonce, dek, _wrap_aad(key_id.encode("ascii"), ctx))
    return key_id, wrap_nonce, wrapped


def encrypt(plaintext: bytes | str, *, keys: KeySource, context: bytes | str = b"") -> bytes:
    """Encrypt with a fresh data key wrapped by the current KEK.

    ``context`` binds the ciphertext to where it lives (for example
    ``"customers.email:42"``); decrypting elsewhere fails.
    """
    data = f.as_bytes(plaintext, field="plaintext")
    f.check_plaintext(data)
    ctx = f.context_bytes(context)
    dek = AESGCM.generate_key(bit_length=256)
    nonce = os.urandom(NONCE_BYTES)
    ciphertext = AESGCM(dek).encrypt(nonce, data, _HEAD + ctx)
    key_id, wrap_nonce, wrapped = _wrap_dek(dek, keys, ctx)
    return _assemble(key_id, wrap_nonce, wrapped, nonce, ciphertext)


def decrypt(blob: bytes, *, keys: KeySource, context: bytes | str = b"") -> bytes:
    key_id, wrap_nonce, wrapped, nonce, ciphertext = _parse(blob)
    ctx = f.context_bytes(context)
    dek = _unwrap_dek(key_id, wrap_nonce, wrapped, keys, ctx)
    try:
        return AESGCM(dek).decrypt(nonce, ciphertext, _HEAD + ctx)
    except InvalidTag:
        raise DecryptionError() from None


def rewrap(blob: bytes, *, keys: KeySource, context: bytes | str = b"") -> bytes:
    """Re-wrap the data key under the current KEK; the ciphertext stays unchanged."""
    key_id, wrap_nonce, wrapped, nonce, ciphertext = _parse(blob)
    ctx = f.context_bytes(context)
    dek = _unwrap_dek(key_id, wrap_nonce, wrapped, keys, ctx)
    # Authenticate the payload before re-issuing it, so rewrap never launders tampered data.
    try:
        AESGCM(dek).decrypt(nonce, ciphertext, _HEAD + ctx)
    except InvalidTag:
        raise DecryptionError() from None
    new_id, new_wrap_nonce, new_wrapped = _wrap_dek(dek, keys, ctx)
    return _assemble(new_id, new_wrap_nonce, new_wrapped, nonce, ciphertext)


def key_id_of(blob: bytes) -> str:
    return _parse(blob)[0]


def needs_rewrap(blob: bytes, *, keys: KeySource) -> bool:
    return key_id_of(blob) != keys.current_key_id()


def encrypt_text(plaintext: str, *, keys: KeySource, context: bytes | str = b"") -> str:
    """Text form for database columns and JSON: ``jc1.<base64url>``."""
    return f.to_text(f.TEXT_PREFIX, encrypt(plaintext, keys=keys, context=context))


def decrypt_text(token: str, *, keys: KeySource, context: bytes | str = b"") -> str:
    data = decrypt(f.from_text(f.TEXT_PREFIX, token), keys=keys, context=context)
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise FormatError("Decrypted value is not UTF-8 text.") from exc


def rewrap_text(token: str, *, keys: KeySource, context: bytes | str = b"") -> str:
    return f.to_text(f.TEXT_PREFIX, rewrap(f.from_text(f.TEXT_PREFIX, token), keys=keys, context=context))


def is_encrypted_text(value: object) -> bool:
    return isinstance(value, str) and value.startswith(f.TEXT_PREFIX)
