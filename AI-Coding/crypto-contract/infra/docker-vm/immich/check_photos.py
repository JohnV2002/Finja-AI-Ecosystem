"""
============================================================================
Project: J. Apps - AI-Coding Tooling
Module: AI-Coding/crypto-contract / infra/docker-vm/immich/check_photos.py
Author: J. Apps (JohnV2002 / Sodakiller1)
Version: 0.9.0
Description: Is every photo and video Immich knows really there and unchanged? Reads path and SHA-1
  of every original from Immich's database and compares them with the files. Prints numbers only,
  the names of damaged files go into a list for the owner.
New in v0.9.0: first version.
Copyright (c) 2026 J. Apps - Licensed under the MIT License.
============================================================================

Usage: check_photos.py <data folder> <list for problems>  < lines of "path<TAB>sha1 in hex"
Exit 0 only when nothing is missing or changed.
"""
from __future__ import annotations

import hashlib
import sys
import time
from pathlib import Path

INSIDE = "/data/"  # where the container sees the data folder


def sha1(path: Path) -> str:
    digest = hashlib.sha1(usedforsecurity=False)  # Immich's own checksum, only compared
    with path.open("rb") as handle:  # NOSONAR root names the data folder; problem() refuses paths outside
        while chunk := handle.read(4 * 1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def problem(root: Path, inside: str, expected: str) -> str:
    """What is wrong with one original, or an empty text."""
    if not inside.startswith(INSIDE) or ".." in Path(inside).parts:
        return "unknown path"
    path = root / inside.removeprefix(INSIDE)
    try:
        return "" if sha1(path) == expected else "changed"
    except FileNotFoundError:
        return "missing"
    except OSError:
        return "unreadable"


def main(root: Path, report: Path) -> int:
    originals = [line.rstrip("\n").split("\t") for line in sys.stdin if line.strip()]
    if not originals:
        print("FAILED: the database names no photos, that cannot be right")
        return 1
    bad, told = [], time.monotonic()
    for number, (inside, expected) in enumerate(originals, 1):
        wrong = problem(root, inside, expected)
        if wrong:
            bad.append(f"{wrong}\t{inside}")
        if time.monotonic() - told > 30:
            told = time.monotonic()
            print(f"  {number} of {len(originals)} checked, {len(bad)} problems", flush=True)
    if bad:
        report.write_text("\n".join(bad) + "\n", encoding="utf-8")  # NOSONAR root names the list
        report.chmod(0o600)
        print(f"FAILED: {len(bad)} of {len(originals)} have a problem, see {report}")
        return 1
    print(f"OK: all {len(originals)} photos and videos are there and unchanged")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    raise SystemExit(main(Path(sys.argv[1]), Path(sys.argv[2])))
