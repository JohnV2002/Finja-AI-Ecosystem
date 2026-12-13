"""
======================================================================
                         jcrypto (Crypto Contract)
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  jcrypto / hybrid.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 0.3.0
  Description: Post-quantum hybrid public-key sealing (X25519 + ML-KEM-768).

  New in v0.1.0:
    - Hybrid key pairs, seal/open with HKDF-SHA-384 combiner and AES-256-GCM

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License.

======================================================================
"""

from __future__ import annotations

import hashlib
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import mlkem, x25519
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from . import _format as f
from .errors import DecryptionError, FormatError, KeyMaterialError

# Use: seal data to a recipient that only holds a public key (backups, secrets
# delivered to a host, key escrow). Security holds while EITHER X25519 OR
# ML-KEM-768 stays unbroken: both shared secrets feed one KDF together with the
# full transcript (ephemeral key, KEM ciphertext, recipient keys).
#
# Wire format v1:
#   "JC" | version | 0x10 | eph_x25519_pub(32) | mlkem_ct(1088) | nonce(12) | ciphertext+tag

LABEL = b"jcrypto/hybrid/x25519-mlkem768/v1"
X25519_BYTES = 32
MLKEM768_PUBLIC_BYTES = 1184
MLKEM768_CIPHERTEXT_BYTES = 1088
MLKEM_SEED_BYTES = 64
NONCE_BYTES = 12
_HEAD = f.header(f.MAGIC_DATA, f.SUITE_HYBRID_X25519_MLKEM768)


class HybridPublicKey:
    def __init__(self, x_public: x25519.X25519PublicKey, kem_public: mlkem.MLKEM768PublicKey) -> None:
        self._x = x_public
        self._kem = kem_public

    def to_bytes(self) -> bytes:
        return (f.MAGIC_KEY + bytes((f.FORMAT_VERSION, f.KIND_KEM_PUBLIC))
                + self._x.public_bytes_raw() + self._kem.public_bytes_raw())

    def to_text(self) -> str:
        return f.to_text(f.KEY_TEXT_PREFIX, self.to_bytes())

    @classmethod
    def from_bytes(cls, data: bytes) -> HybridPublicKey:
        body = _key_body(data, f.KIND_KEM_PUBLIC, X25519_BYTES + MLKEM768_PUBLIC_BYTES)
        try:
            return cls(x25519.X25519PublicKey.from_public_bytes(body[:X25519_BYTES]),
                       mlkem.MLKEM768PublicKey.from_public_bytes(body[X25519_BYTES:]))
        except ValueError as exc:
            raise KeyMaterialError() from exc

    @classmethod
    def from_text(cls, text: str) -> HybridPublicKey:
        return cls.from_bytes(f.from_text(f.KEY_TEXT_PREFIX, text))

    def fingerprint(self) -> str:
        """Short, stable identifier for logs and audit (SHA3-256 over the key)."""
        return hashlib.sha3_256(self.to_bytes()).hexdigest()[:32]


class HybridPrivateKey:
    def __init__(self, x_private: x25519.X25519PrivateKey, kem_private: mlkem.MLKEM768PrivateKey) -> None:
        self._x = x_private
        self._kem = kem_private

    @classmethod
    def generate(cls) -> HybridPrivateKey:
        return cls(x25519.X25519PrivateKey.generate(), mlkem.MLKEM768PrivateKey.generate())

    def public_key(self) -> HybridPublicKey:
        return HybridPublicKey(self._x.public_key(), self._kem.public_key())

    def to_bytes(self) -> bytes:
        """Raw private key. Store it only in the trust tier or encrypted at rest."""
        return (f.MAGIC_KEY + bytes((f.FORMAT_VERSION, f.KIND_KEM_PRIVATE))
                + self._x.private_bytes_raw() + self._kem.private_bytes_raw())

    @classmethod
    def from_bytes(cls, data: bytes) -> HybridPrivateKey:
        body = _key_body(data, f.KIND_KEM_PRIVATE, X25519_BYTES + MLKEM_SEED_BYTES)
        try:
            return cls(x25519.X25519PrivateKey.from_private_bytes(body[:X25519_BYTES]),
                       mlkem.MLKEM768PrivateKey.from_seed_bytes(body[X25519_BYTES:]))
        except ValueError as exc:
            raise KeyMaterialError() from exc

    def __repr__(self) -> str:
        return f"HybridPrivateKey(public={self.public_key().fingerprint()})"


def _key_body(data: bytes, kind: int, length: int) -> bytes:
    if not isinstance(data, (bytes, bytearray)):
        raise FormatError()
    data = bytes(data)
    if len(data) != 4 + length or data[:2] != f.MAGIC_KEY or data[2] != f.FORMAT_VERSION or data[3] != kind:
        raise FormatError("Not a jcrypto key of the expected kind.")
    return data[4:]


def _derive(ss_kem: bytes, ss_x: bytes, eph_pub: bytes, kem_ct: bytes, recipient: HybridPublicKey) -> bytes:
    info = (LABEL + eph_pub + recipient._x.public_bytes_raw()
            + hashlib.sha3_256(kem_ct).digest()
            + hashlib.sha3_256(recipient._kem.public_bytes_raw()).digest())
    return HKDF(algorithm=hashes.SHA384(), length=32, salt=None, info=info).derive(ss_kem + ss_x)


def seal(plaintext: bytes | str, recipient: HybridPublicKey, *, context: bytes | str = b"") -> bytes:
    data = f.as_bytes(plaintext, field="plaintext")
    f.check_plaintext(data)
    ctx = f.context_bytes(context)
    ephemeral = x25519.X25519PrivateKey.generate()
    eph_pub = ephemeral.public_key().public_bytes_raw()
    ss_x = ephemeral.exchange(recipient._x)
    ss_kem, kem_ct = recipient._kem.encapsulate()
    key = _derive(ss_kem, ss_x, eph_pub, kem_ct, recipient)
    nonce = os.urandom(NONCE_BYTES)
    ciphertext = AESGCM(key).encrypt(nonce, data, _HEAD + ctx)
    return _HEAD + eph_pub + kem_ct + nonce + ciphertext


def open_sealed(blob: bytes, private: HybridPrivateKey, *, context: bytes | str = b"") -> bytes:
    if not isinstance(blob, (bytes, bytearray, memoryview)):
        raise FormatError()
    blob = bytes(blob)
    f.expect_header(blob, f.MAGIC_DATA, f.SUITE_HYBRID_X25519_MLKEM768)
    at = 4
    if len(blob) < at + X25519_BYTES + MLKEM768_CIPHERTEXT_BYTES + NONCE_BYTES + 16:
        raise FormatError()
    eph_pub = blob[at:at + X25519_BYTES]
    at += X25519_BYTES
    kem_ct = blob[at:at + MLKEM768_CIPHERTEXT_BYTES]
    at += MLKEM768_CIPHERTEXT_BYTES
    nonce = blob[at:at + NONCE_BYTES]
    ciphertext = blob[at + NONCE_BYTES:]
    ctx = f.context_bytes(context)
    try:
        ss_x = private._x.exchange(x25519.X25519PublicKey.from_public_bytes(eph_pub))
        ss_kem = private._kem.decapsulate(kem_ct)
    except ValueError:
        raise DecryptionError() from None
    key = _derive(ss_kem, ss_x, eph_pub, kem_ct, private.public_key())
    try:
        return AESGCM(key).decrypt(nonce, ciphertext, _HEAD + ctx)
    except InvalidTag:
        raise DecryptionError() from None
