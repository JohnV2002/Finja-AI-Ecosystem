"""
======================================================================
                         jcrypto (Crypto Contract)
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  jcrypto / __init__.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 0.8.0
  Description: Canonical J. Apps crypto runtime; the only crypto API projects call.

  New in v0.1.0:
    - Envelope encryption, PQ hybrid sealing and signatures, Argon2id, MACs, tokens

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License.

======================================================================
"""

from __future__ import annotations

from . import envelope, hybrid, mac, passwords, signing, tokens
from .envelope import decrypt, decrypt_text, encrypt, encrypt_text, rewrap, rewrap_text
from .errors import (
    DecryptionError,
    FormatError,
    JCryptoError,
    KeyMaterialError,
    KeyNotFoundError,
    PolicyError,
    SignatureError,
)
from .hybrid import HybridPrivateKey, HybridPublicKey, open_sealed, seal
from .keys import EnvKeySource, KeySource, StaticKeySource, decode_key, encode_key, new_key
from .passwords import hash_password, needs_rehash, verify_password
from .signing import SigningKey, VerifyKey

__version__ = "0.8.0"
PROFILE = "pq-hybrid-2026"

__all__ = [
    "PROFILE",
    "DecryptionError",
    "EnvKeySource",
    "FormatError",
    "HybridPrivateKey",
    "HybridPublicKey",
    "JCryptoError",
    "KeyMaterialError",
    "KeyNotFoundError",
    "KeySource",
    "PolicyError",
    "SignatureError",
    "SigningKey",
    "StaticKeySource",
    "VerifyKey",
    "__version__",
    "decode_key",
    "decrypt",
    "decrypt_text",
    "encode_key",
    "encrypt",
    "encrypt_text",
    "envelope",
    "hash_password",
    "hybrid",
    "mac",
    "needs_rehash",
    "new_key",
    "open_sealed",
    "passwords",
    "rewrap",
    "rewrap_text",
    "seal",
    "signing",
    "tokens",
    "verify_password",
]
