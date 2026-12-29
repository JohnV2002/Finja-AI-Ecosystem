"""
======================================================================
                        Communication Contract
======================================================================

  Project: Finja - Twitch Interactivity Suite
  Module:  jcomm / __init__.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 3.0.0
  Description: jcomm, the Python runtime of the Communication Contract:
               signed requests, replay protection, strict schemas.

  New in v0.6.0:
    - endpoint control (check_bind, call_endpoint, COMM-110) and
      Analytics Contract events (Receiver observer, call_event)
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

from .endpoints import call_endpoint, check_bind
from .errors import REASONS, EndpointNotDeclared, Refusal
from .observe import call_event, emit, request_event
from .receiver import Accepted, Action, Receiver, env_keys
from .replay import ReplayCache
from .schema import SchemaError, check_supported, validate
from .signatures import content_digest, sign_request, signature_base, verify_request

__version__ = "0.8.0"

__all__ = [
    "REASONS", "Accepted", "Action", "EndpointNotDeclared", "Receiver", "Refusal", "ReplayCache",
    "SchemaError", "call_endpoint", "call_event", "check_bind", "check_supported", "content_digest",
    "emit", "env_keys", "request_event", "sign_request", "signature_base", "validate", "verify_request",
]
