"""
======================================================================
                         Error Contract
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  error_contract/event.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 1.6.1
  Description:
    The privacy-safe error event every language emits and Analytics reuses.

  New in v1.6.0:
    • Error event 1.0: code, fingerprint, affected_file, line - nothing else
    • Reference fingerprint, kept identical to the Analytics Contract sender

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License.

======================================================================
"""

from __future__ import annotations

import hashlib
import re
from typing import Any

EVENT_VERSION = "1.0"
EVENT_FIELDS = ("code", "fingerprint", "affected_file", "line")
CODE_RE = re.compile(r"^[A-Z][A-Z0-9]{1,15}-\d{3,5}$")
FINGERPRINT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
# Credential and settings problems are grouped apart, so dashboards can show "fix the config".
ENV_PREFIX = {"AuthenticationError": "env-auth", "ConfigurationError": "env-config"}


def stable_fingerprint(code: str, module: str, affected_file: str, function: str, kind: str) -> str:
    """sha256("code|module|file|function|kind")[:40], with an env- prefix for config/auth kinds."""
    digest = hashlib.sha256(f"{code}|{module}|{affected_file}|{function}|{kind}".encode()).hexdigest()[:40]
    prefix = ENV_PREFIX.get(kind)
    return f"{prefix}-{digest}" if prefix else digest


def error_event(code: str, *, module: str, affected_file: str, line: int, function: str = "",
                kind: str = "RuntimeError") -> dict[str, Any]:
    """The only error data that may leave a process: no message, context, cause or trace."""
    event = {"code": code, "fingerprint": stable_fingerprint(code, module, affected_file, function, kind),
             "affected_file": affected_file, "line": int(line)}
    problems = validate_error_event(event)
    if problems:
        raise ValueError("; ".join(problems))
    return event


def validate_error_event(event: dict[str, Any]) -> list[str]:
    """Problems with an error event; [] when it follows error event 1.0."""
    problems = [f"unexpected field {key}" for key in event if key not in EVENT_FIELDS]
    if not CODE_RE.fullmatch(str(event.get("code") or "")):
        problems.append("code must look like PREFIX-123")
    if not FINGERPRINT_RE.fullmatch(str(event.get("fingerprint") or "")):
        problems.append("fingerprint is invalid")
    affected = str(event.get("affected_file") or "")
    if not affected or affected.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", affected) or ".." in affected.split("/"):
        problems.append("affected_file must be project-relative")
    line = event.get("line")
    if not isinstance(line, int) or isinstance(line, bool) or line < 1:
        problems.append("line must be a positive integer (the collector rejects 0)")
    return problems
