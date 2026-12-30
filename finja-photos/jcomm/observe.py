"""
======================================================================
                        Communication Contract
======================================================================

  Project: Finja - Twitch Interactivity Suite
  Module:  jcomm / observe.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 1.0.0
  Description: Analytics Contract events for service-to-service traffic
               (rule C13): verdicts, refusals and latency, privacy-safe.

  New in v0.6.0:
    - request_event (receiver), call_event (caller), emit

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License.

======================================================================
"""

from __future__ import annotations

import logging
import re
import uuid
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any

# The observer is the project's analytics sender (for example AnalyticsSender.enqueue of the
# canonical analytics_sender.py). No observer means no events and no extra work.
Observer = Callable[[dict[str, Any]], None]

LOGGER = logging.getLogger("jcomm")
# Refusals are counted against the contract that declares the action: a
# project-relative file, as the Analytics Contract requires for error events.
AFFECTED_FILE = "communication_contract.json"
PROJECT_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
CODE = re.compile(r"^[A-Z][A-Z0-9_]*-[0-9]+$")
SAFE = re.compile(r"[^a-z0-9._-]+")
FAILURES = frozenset({"timeout", "unreachable", "status", "refused"})
MAX_TAG = 128


def _safe(value: str) -> str:
    return SAFE.sub("-", value.lower()).strip("-")[:MAX_TAG] or "unknown"


def _envelope(project_id: str, name: str, kind: str, outcome: str, duration_ms: float) -> dict[str, Any]:
    if not PROJECT_ID.fullmatch(project_id):
        raise ValueError("project_id must be an Analytics Contract project id like 'mistress-raccoon'")
    return {
        "schema_version": "1.0",
        "event_id": uuid.uuid4().hex,  # a new occurrence always gets a new ID
        "timestamp": datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
        "project_id": project_id,
        "module": "jcomm",
        "event_name": name,
        "kind": kind,
        "outcome": outcome,
        "duration_ms": round(max(0.0, float(duration_ms)), 3),
        "unit": "ms",
    }


def _error(code: str, fingerprint: str) -> dict[str, Any]:
    return {"code": code, "fingerprint": fingerprint[:128], "affected_file": AFFECTED_FILE, "line": None}


def request_event(project_id: str, service: str, action: str | None, duration_ms: float, *,
                  refusal: Any = None, caller: str | None = None) -> dict[str, Any]:
    """One checked request at the receiver: a timing on success, an error event on refusal.

    Carries only the declared action, the verified caller, the verdict and the time.
    Never paths, query values, bodies, headers, signatures or keys.
    """
    operation = _safe(action) if action else "unknown"
    if refusal is None:
        event = _envelope(project_id, "comm.request", "timing", "success", duration_ms)
    else:
        event = _envelope(project_id, "comm.request", "error", "failure", duration_ms)
        event["error"] = _error(refusal.code, f"comm-{refusal.reason}-{operation}")
    event["tags"] = {"component": "jcomm", "operation": operation,
                     "outcome": "accepted" if refusal is None else "refused"}
    extensions: dict[str, Any] = {"x_service": _safe(service)}
    if caller:
        extensions["x_caller"] = _safe(caller)
    if refusal is not None:
        extensions.update(x_reason=refusal.reason, x_status=refusal.status)
    event["extensions"] = extensions
    return event


def call_event(project_id: str, service: str, action: str, duration_ms: float, *,
               status: int | None = None, failure: str | None = None,
               code: str | None = None) -> dict[str, Any]:
    """One outgoing call at the caller: latency and outcome.

    ``status`` is the HTTP status the receiver answered. ``failure`` is 'timeout',
    'unreachable', 'status' or 'refused' when the call did not succeed. ``code`` is a
    structured Error Contract code: the COMM code of a receiver's refusal or the caller's
    own code; with it the event is an error event.
    """
    if failure is not None and failure not in FAILURES:
        raise ValueError(f"failure must be one of {sorted(FAILURES)}")
    if code is not None and not CODE.fullmatch(code):
        raise ValueError("code must be a structured Error Contract code like COMM-430")
    ok = failure is None and (status is None or 200 <= status < 300)
    operation = _safe(action)
    if code is not None and not ok:
        event = _envelope(project_id, "comm.call", "error", "failure", duration_ms)
        event["error"] = _error(code, f"comm-call-{_safe(service)}-{operation}-{code.lower()}")
    else:
        event = _envelope(project_id, "comm.call", "timing", "success" if ok else "failure", duration_ms)
    event["tags"] = {"component": "jcomm", "operation": operation, "outcome": "ok" if ok else "failed"}
    extensions: dict[str, Any] = {"x_service": _safe(service)}
    if status is not None:
        extensions["x_status"] = int(status)
    if not ok:
        extensions["x_failure"] = failure or "status"
    event["extensions"] = extensions
    return event


def emit(observer: Observer | None, event: dict[str, Any]) -> None:
    """Hand an event to the observer. Analytics never enters the business path: an observer
    that fails is logged once per call by type only and the request goes on (Analytics Contract)."""
    if observer is None:
        return
    try:
        observer(event)
    except Exception as exc:  # noqa: BLE001 - analytics must never change a request's verdict
        LOGGER.debug("jcomm observer failed: %s", type(exc).__name__)
