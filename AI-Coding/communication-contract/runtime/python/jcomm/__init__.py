"""
======================================================================
                        Communication Contract
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  jcomm / __init__.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 0.5.0
  Description: jcomm, the Python runtime of the Communication Contract:
               signed requests, replay protection, strict schemas.

  New in v0.3.0:
    - path parameters (Accepted.params), COMM error codes
  New in v0.2.0:
    - sign_request / verify_request (RFC 9421 jcomm-v1), Receiver,
      ReplayCache, schema validator, env_keys

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License.

======================================================================
"""

from .errors import REASONS, Refusal
from .receiver import Accepted, Action, Receiver, env_keys
from .replay import ReplayCache
from .schema import SchemaError, check_supported, validate
from .signatures import content_digest, sign_request, signature_base, verify_request

__version__ = "0.5.0"

__all__ = [
    "REASONS", "Accepted", "Action", "Receiver", "Refusal", "ReplayCache", "SchemaError",
    "check_supported", "content_digest", "env_keys", "sign_request", "signature_base",
    "validate", "verify_request",
]
