"""
======================================================================
                         jcrypto (Crypto Contract)
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  jcrypto / tokens.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 0.9.0
  Description: Secure random tokens and generated secrets from the OS CSPRNG.

  New in v0.1.0:
    - token_bytes, token_hex, token_urlsafe and generate_password

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License.

======================================================================
"""

from __future__ import annotations

import math
import secrets
import string

from .errors import PolicyError

# All randomness comes from the operating system (secrets -> getrandom/BCryptGenRandom).
# Physical entropy (Sir Fisholot) is mixed into the OS pool on the trust VM and
# is never read directly by applications.

MIN_TOKEN_BYTES = 16
DEFAULT_TOKEN_BYTES = 32
PASSWORD_ALPHABET = string.ascii_letters + string.digits + "-_.~+=!@%"


def _size(nbytes: int) -> int:
    if not isinstance(nbytes, int) or nbytes < MIN_TOKEN_BYTES:
        raise PolicyError(f"Tokens need at least {MIN_TOKEN_BYTES} random bytes.")
    return nbytes


def token_bytes(nbytes: int = DEFAULT_TOKEN_BYTES) -> bytes:
    return secrets.token_bytes(_size(nbytes))


def token_hex(nbytes: int = DEFAULT_TOKEN_BYTES) -> str:
    return secrets.token_hex(_size(nbytes))


def token_urlsafe(nbytes: int = DEFAULT_TOKEN_BYTES) -> str:
    return secrets.token_urlsafe(_size(nbytes))


def generate_password(length: int = 32, alphabet: str = PASSWORD_ALPHABET) -> str:
    """Machine password for services (.env rotation). At least 128 bits of entropy."""
    if not isinstance(alphabet, str) or len(set(alphabet)) < 16:
        raise PolicyError("The alphabet needs at least 16 distinct characters.")
    if length * math.log2(len(set(alphabet))) < 128:
        raise PolicyError("Generated passwords must carry at least 128 bits of entropy.")
    return "".join(secrets.choice(alphabet) for _ in range(length))
