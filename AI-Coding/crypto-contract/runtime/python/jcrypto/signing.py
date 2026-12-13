"""
======================================================================
                         jcrypto (Crypto Contract)
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  jcrypto / signing.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 0.3.0
  Description: Hybrid signatures (Ed25519 + ML-DSA-65); both must verify.

  New in v0.1.0:
    - Signing and verify keys, context-separated sign/verify, text forms

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License.

======================================================================
"""

from __future__ import annotations

import hashlib

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric import ed25519, mldsa

from . import _format as f
from .errors import FormatError, KeyMaterialError, SignatureError

# A signature is valid only if BOTH Ed25519 and ML-DSA-65 verify, so a forger
# has to break both schemes. The context is length-prefixed into the signed
# message, so a signature for "release" never verifies as "token".
#
# Wire format v1: "JG" | version | 0x20 | ed25519_sig(64) | mldsa65_sig(3309)

LABEL = b"jcrypto/sig/ed25519-mldsa65/v1"
ED25519_SIG = 64
MLDSA65_SIG = 3309
ED25519_KEY = 32
MLDSA65_SEED = 32
MLDSA65_PUBLIC = 1952
_HEAD = f.header(f.MAGIC_SIG, f.SUITE_SIG_ED25519_MLDSA65)


def _message(message: bytes | str, context: bytes | str) -> bytes:
    return LABEL + f.context_bytes(context) + f.as_bytes(message, field="message")


def _key_body(data: bytes, kind: int, length: int) -> bytes:
    if not isinstance(data, (bytes, bytearray)):
        raise FormatError()
    data = bytes(data)
    if len(data) != 4 + length or data[:2] != f.MAGIC_KEY or data[2] != f.FORMAT_VERSION or data[3] != kind:
        raise FormatError("Not a jcrypto key of the expected kind.")
    return data[4:]


class VerifyKey:
    def __init__(self, ed: ed25519.Ed25519PublicKey, pq: mldsa.MLDSA65PublicKey) -> None:
        self._ed = ed
        self._pq = pq

    def to_bytes(self) -> bytes:
        return (f.MAGIC_KEY + bytes((f.FORMAT_VERSION, f.KIND_SIG_PUBLIC))
                + self._ed.public_bytes_raw() + self._pq.public_bytes_raw())

    def to_text(self) -> str:
        return f.to_text(f.KEY_TEXT_PREFIX, self.to_bytes())

    @classmethod
    def from_bytes(cls, data: bytes) -> VerifyKey:
        body = _key_body(data, f.KIND_SIG_PUBLIC, ED25519_KEY + MLDSA65_PUBLIC)
        try:
            return cls(ed25519.Ed25519PublicKey.from_public_bytes(body[:ED25519_KEY]),
                       mldsa.MLDSA65PublicKey.from_public_bytes(body[ED25519_KEY:]))
        except ValueError as exc:
            raise KeyMaterialError() from exc

    @classmethod
    def from_text(cls, text: str) -> VerifyKey:
        return cls.from_bytes(f.from_text(f.KEY_TEXT_PREFIX, text))

    def fingerprint(self) -> str:
        return hashlib.sha3_256(self.to_bytes()).hexdigest()[:32]

    def verify(self, signature: bytes, message: bytes | str, *, context: bytes | str = b"") -> None:
        """Raise ``SignatureError`` unless both signatures are valid."""
        if not isinstance(signature, (bytes, bytearray)):
            raise SignatureError()
        signature = bytes(signature)
        if len(signature) != 4 + ED25519_SIG + MLDSA65_SIG or signature[:4] != _HEAD:
            raise SignatureError()
        signed = _message(message, context)
        ed_sig = signature[4:4 + ED25519_SIG]
        pq_sig = signature[4 + ED25519_SIG:]
        try:
            self._ed.verify(ed_sig, signed)
            self._pq.verify(pq_sig, signed)
        except InvalidSignature:
            raise SignatureError() from None

    def is_valid(self, signature: bytes, message: bytes | str, *, context: bytes | str = b"") -> bool:
        try:
            self.verify(signature, message, context=context)
        except SignatureError:
            return False
        return True


class SigningKey:
    def __init__(self, ed: ed25519.Ed25519PrivateKey, pq: mldsa.MLDSA65PrivateKey) -> None:
        self._ed = ed
        self._pq = pq

    @classmethod
    def generate(cls) -> SigningKey:
        return cls(ed25519.Ed25519PrivateKey.generate(), mldsa.MLDSA65PrivateKey.generate())

    def verify_key(self) -> VerifyKey:
        return VerifyKey(self._ed.public_key(), self._pq.public_key())

    def sign(self, message: bytes | str, *, context: bytes | str = b"") -> bytes:
        signed = _message(message, context)
        return _HEAD + self._ed.sign(signed) + self._pq.sign(signed)

    def to_bytes(self) -> bytes:
        """Raw private key. Store it only in the trust tier or encrypted at rest."""
        return (f.MAGIC_KEY + bytes((f.FORMAT_VERSION, f.KIND_SIG_PRIVATE))
                + self._ed.private_bytes_raw() + self._pq.private_bytes_raw())

    @classmethod
    def from_bytes(cls, data: bytes) -> SigningKey:
        body = _key_body(data, f.KIND_SIG_PRIVATE, ED25519_KEY + MLDSA65_SEED)
        try:
            return cls(ed25519.Ed25519PrivateKey.from_private_bytes(body[:ED25519_KEY]),
                       mldsa.MLDSA65PrivateKey.from_seed_bytes(body[ED25519_KEY:]))
        except ValueError as exc:
            raise KeyMaterialError() from exc

    def __repr__(self) -> str:
        return f"SigningKey(verify={self.verify_key().fingerprint()})"


def signature_to_text(signature: bytes) -> str:
    return f.to_text(f.SIG_TEXT_PREFIX, signature)


def signature_from_text(text: str) -> bytes:
    return f.from_text(f.SIG_TEXT_PREFIX, text)
