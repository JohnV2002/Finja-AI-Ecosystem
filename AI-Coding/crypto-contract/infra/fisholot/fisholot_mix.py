#!/usr/bin/env python3
"""
======================================================================
                           Crypto Contract
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  infra/fisholot / fisholot_mix.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 0.8.0
  Description: Trust VM side of Sir Fisholot: mixes conditioned camera blocks into
               the kernel entropy pool without crediting any entropy.

  New in v0.5.0:
    - Forced command of the "sir-fisholot" SSH key (request "mix", nothing else)
    - Accepts 32-byte SHA-256 blocks only (32 B .. 64 KiB per call), refuses
      repeated or constant blocks, then writes them to /dev/random: the kernel
      mixes them in and credits nothing, so the pool can never get weaker, even
      if the camera fails or the input is manipulated. No root needed.
    - Counts only in ~/.local/state/fisholot/stats.json; the bytes themselves are
      never stored or logged.

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License.

======================================================================
"""

from __future__ import annotations

import json
import os
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

BLOCK = 32
MAX_BYTES = 64 * 1024
POOL = "/dev/random"  # writing mixes without credit (crediting needs RNDADDENTROPY and root)
STATE = Path.home() / ".local/state/fisholot/stats.json"


def check(data: bytes) -> str | None:
    """Reason to refuse, or None. Cheap sanity only: the phone already health-tests every frame."""
    if len(data) > MAX_BYTES:
        return "too large"
    if len(data) < BLOCK or len(data) % BLOCK:
        return "not whole 32-byte blocks"
    blocks = [data[i:i + BLOCK] for i in range(0, len(data), BLOCK)]
    if len(set(blocks)) != len(blocks):
        return "repeated block"
    if any(len(set(block)) == 1 for block in blocks):
        return "constant block"
    return None


def record(state: Path, accepted: int, reason: str | None, now: float) -> dict:
    import fcntl  # Linux only; the trust VM is where this runs

    state.parent.mkdir(parents=True, exist_ok=True)
    with open(state.with_suffix(".lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            stats = json.loads(state.read_text())
        except (OSError, ValueError):
            stats = {}
        day = datetime.fromtimestamp(now, UTC).strftime("%Y-%m-%d")
        if stats.get("day") != day:
            stats.update(day=day, bytes_today=0, mixes_today=0, rejected_today=0)
        if reason:
            stats["rejected_today"] = stats.get("rejected_today", 0) + 1
            stats["rejected_total"] = stats.get("rejected_total", 0) + 1
            stats["last_reject_reason"] = reason
            stats["last_reject_at"] = datetime.fromtimestamp(now, UTC).isoformat(timespec="seconds")
        else:
            stats["bytes_today"] = stats.get("bytes_today", 0) + accepted
            stats["bytes_total"] = stats.get("bytes_total", 0) + accepted
            stats["mixes_today"] = stats.get("mixes_today", 0) + 1
            stats["last_mix_at"] = datetime.fromtimestamp(now, UTC).isoformat(timespec="seconds")
        temporary = state.with_suffix(".tmp")
        temporary.write_text(json.dumps(stats, sort_keys=True) + "\n")
        temporary.replace(state)
    return stats


def mix(data: bytes, pool: str = POOL) -> None:
    with open(pool, "wb", buffering=0) as target:
        target.write(data)


def main() -> int:
    if os.environ.get("SSH_ORIGINAL_COMMAND", "mix") != "mix":
        sys.stderr.write("fisholot: unknown request\n")
        return 2
    data = sys.stdin.buffer.read(MAX_BYTES + 1)
    reason = check(data)
    if reason is None:
        try:
            mix(data)
        except OSError as err:
            reason = f"pool not writable ({type(err).__name__})"
    record(STATE, len(data), reason, time.time())
    if reason:
        sys.stderr.write(f"fisholot: refused: {reason}\n")
        return 1
    sys.stdout.write(f"fisholot: mixed {len(data)} bytes\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
