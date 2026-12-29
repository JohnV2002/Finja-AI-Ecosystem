"""
======================================================================
                        Communication Contract
======================================================================

  Project: Finja - Twitch Interactivity Suite
  Module:  jcomm / errors.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 1.6.0
  Description: Refusals a receiver answers with (rule C8) and the
               endpoint error raised at startup (rule C12).

  New in v0.6.0:
    - EndpointNotDeclared (COMM-110); refusals carry the action and the
      verified caller for analytics
  New in v0.3.0:
    - every refusal carries its COMM code
  New in v0.2.0:
    - Refusal with HTTP status, stable reason and COMM error code

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License.

======================================================================
"""

from __future__ import annotations

# reason -> (HTTP status, Error Contract code). COMM is jcomm's own namespace
# (public legend: error_contract.json at the repository root). Callers branch
# on the reason; the code is what logs and dashboards show.
REASONS: dict[str, tuple[int, str]] = {
    "unsigned": (401, "COMM-401"),
    "bad-signature": (401, "COMM-402"),
    "bad-digest": (401, "COMM-403"),
    "expired": (401, "COMM-404"),
    "unknown-caller": (401, "COMM-405"),
    "forbidden": (403, "COMM-410"),
    "replay": (409, "COMM-430"),
    "unknown-action": (404, "COMM-620"),
    "too-large": (413, "COMM-640"),
    "schema": (422, "COMM-650"),
    "busy": (503, "COMM-860"),
}


class Refusal(Exception):
    """A request the receiver refuses. Never carries payload values (rule C8)."""

    def __init__(self, reason: str, detail: str = "") -> None:
        if reason not in REASONS:
            raise ValueError(f"unknown refusal reason: {reason}")
        self.reason = reason
        self.status, self.code = REASONS[reason]
        self.detail = detail[:200]
        # Set by Receiver.check: the declared action and the caller, but only once its
        # signature verified (an unverified keyid is attacker-chosen and never reported).
        self.action: str | None = None
        self.caller: str | None = None
        super().__init__(f"{self.code} {reason}" + (f": {self.detail}" if self.detail else ""))

    def to_dict(self) -> dict[str, str | int]:
        """Body for the HTTP answer: status, code and reason only (never payload values)."""
        return {"status": self.status, "code": self.code, "reason": self.reason}


class EndpointNotDeclared(ValueError):
    """COMM-110: a listen port, bind address or call endpoint the contract does not allow (rule C12).

    Raised at startup, before anything listens or calls. The message names the port or the
    environment variable, never the endpoint's value.
    """

    code = "COMM-110"

    def __init__(self, message: str) -> None:
        super().__init__(f"{self.code} {message[:300]}")
