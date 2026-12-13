"""
======================================================================
                         jcrypto (Crypto Contract)
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  jcrypto / passwords.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 0.3.0
  Description: Argon2id password hashing with rehash detection.

  New in v0.1.0:
    - hash_password, verify_password and needs_rehash (RFC 9106 parameters)

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License.

======================================================================
"""

from __future__ import annotations

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from .errors import FormatError, PolicyError

# RFC 9106 second recommended option: t=3, m=64 MiB, p=4. Stored hashes carry
# their parameters, so raising them later only needs needs_rehash() on login.
TIME_COST = 3
MEMORY_COST_KIB = 64 * 1024
PARALLELISM = 4
MAX_PASSWORD_CHARS = 1024

_HASHER = PasswordHasher(time_cost=TIME_COST, memory_cost=MEMORY_COST_KIB, parallelism=PARALLELISM,
                         hash_len=32, salt_len=16, type=Type.ID)


def _check(password: object) -> str:
    if not isinstance(password, str) or not password:
        raise PolicyError("Password must be a non-empty string.")
    if len(password) > MAX_PASSWORD_CHARS:
        raise PolicyError("Password is too long.")
    return password


def hash_password(password: str) -> str:
    return _HASHER.hash(_check(password))


def verify_password(stored_hash: str, password: str) -> bool:
    """True on match, False on mismatch. Malformed stored hashes raise FormatError."""
    try:
        return _HASHER.verify(stored_hash, _check(password))
    except VerifyMismatchError:
        return False
    except InvalidHashError as exc:
        raise FormatError("Stored password hash is not a valid Argon2 hash.") from exc
    except VerificationError:
        return False


def needs_rehash(stored_hash: str) -> bool:
    try:
        return _HASHER.check_needs_rehash(stored_hash)
    except InvalidHashError as exc:
        raise FormatError("Stored password hash is not a valid Argon2 hash.") from exc
