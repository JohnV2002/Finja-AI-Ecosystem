"""
======================================================================
                        Communication Contract
======================================================================

  Project: Finja - Twitch Interactivity Suite
  Module:  jcomm / replay.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 3.0.0
  Description: Replay protection (rule C6): every (caller, nonce) pair is
               accepted once within the signature window.

  New in v0.2.0:
    - Thread-safe in-process cache with a hard size cap (fail closed)

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License.

======================================================================
"""

from __future__ import annotations

import threading

from .errors import Refusal


class ReplayCache:
    """Remembers accepted nonces until their signature can no longer be valid.

    One cache per receiving process. A receiver that runs several processes
    behind one port needs a shared store instead (declare it in the contract).
    When the cache is full it refuses new requests rather than forgetting
    nonces early: forgetting would reopen the replay window.
    """

    def __init__(self, window: int = 60, max_entries: int = 100_000) -> None:
        if not 1 <= window <= 300:
            raise ValueError("window must be 1..300 seconds")
        self.window = window
        self.max_entries = max_entries
        self._seen: dict[tuple[str, str], float] = {}
        self._lock = threading.Lock()

    def _prune(self, now: float) -> None:
        self._seen = {entry: until for entry, until in self._seen.items() if until > now}

    def register(self, caller: str, nonce: str, created: int, now: float) -> None:
        """Accept a nonce once; raise ``Refusal('replay')`` on reuse."""
        entry = (caller, nonce)
        # A signature created at `created` is accepted until created + window.
        until = created + self.window + 1
        with self._lock:
            if entry in self._seen and self._seen[entry] > now:
                raise Refusal("replay")
            if len(self._seen) >= self.max_entries:
                self._prune(now)
                if len(self._seen) >= self.max_entries:
                    raise Refusal("busy", "replay cache full")
            self._seen[entry] = until

    def __len__(self) -> int:
        with self._lock:
            return len(self._seen)
