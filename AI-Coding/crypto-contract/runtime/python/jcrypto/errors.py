"""
======================================================================
                         jcrypto (Crypto Contract)
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  jcrypto / errors.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 0.5.0
  Description: Typed jcrypto failures with stable reasons and no secret detail.

  New in v0.1.0:
    - Base error plus format, decryption, key, policy and signature failures

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License.

======================================================================
"""

from __future__ import annotations


class JCryptoError(Exception):
    """Base class. ``reason`` is stable and safe to log or map to a project code.

    Messages never contain key material, plaintext or ciphertext. Consuming
    projects map ``reason`` to their own Error Contract codes.
    """

    reason = "jcrypto_error"
    default_message = "Cryptographic operation failed."

    def __init__(self, message: str | None = None) -> None:
        super().__init__(message or self.default_message)


class FormatError(JCryptoError):
    reason = "invalid_format"
    default_message = "Input is not a supported jcrypto format."


class DecryptionError(JCryptoError):
    """Raised for every authentication failure, deliberately without detail."""

    reason = "decryption_failed"
    default_message = "Decryption failed."


class KeyNotFoundError(JCryptoError):
    reason = "unknown_key"
    default_message = "The referenced key is not available."


class KeyMaterialError(JCryptoError):
    reason = "invalid_key"
    default_message = "Key material is missing or malformed."


class PolicyError(JCryptoError):
    reason = "policy_violation"
    default_message = "The request violates the jcrypto policy."


class SignatureError(JCryptoError):
    reason = "invalid_signature"
    default_message = "Signature verification failed."
