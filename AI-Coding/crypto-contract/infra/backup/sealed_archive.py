"""
============================================================================
Project: J. Apps - AI-Coding Tooling
Module: AI-Coding/crypto-contract / infra/backup/sealed_archive.py
Author: J. Apps (JohnV2002 / Sodakiller1)
Version: 0.7.0
Description: Seals a tar stream into hybrid post-quantum encrypted parts (jcrypto,
  X25519 + ML-KEM-768, AES-256-GCM) and opens or verifies it again.
New in v0.2.0: generic copy of the Finja V2 archive tool; SEALED_ARCHIVE_LABEL selects the context label
  (default finja-v2-archive keeps old archives readable), so each backup set gets its own domain.
Copyright (c) 2026 J. Apps - Licensed under the MIT License.
============================================================================

Usage (private key never touches disk or screen; it is piped from/to OpenBao):
  keygen  ARCHIVE_DIR            -> writes ARCHIVE_DIR/public.key, prints the private key to stdout
  seal    ARCHIVE_DIR  < tar     -> writes part-NNNN.sealed + manifest.sealed + checksums.json
  verify  ARCHIVE_DIR  < privkey -> decrypts in memory, checks every hash, prints a summary
  open    ARCHIVE_DIR  < privkey -> writes the original tar stream to stdout (pipe into tar -x)
Needs the jcrypto runtime (crypto-contract/runtime/python) on PYTHONPATH.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import sys
from pathlib import Path

from jcrypto.hybrid import HybridPrivateKey, HybridPublicKey, open_sealed, seal

CHUNK = 64 * 1024 * 1024
LABEL = os.environ.get("SEALED_ARCHIVE_LABEL", "finja-v2-archive")


def _ctx(kind: str, index: int = 0) -> str:
    return f"{LABEL}:{kind}:{index}"


def keygen(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    private = HybridPrivateKey.generate()
    (folder / "public.key").write_text(private.public_key().to_text() + "\n", encoding="utf-8")
    sys.stdout.write(base64.b64encode(private.to_bytes()).decode("ascii"))


def seal_stream(folder: Path) -> None:
    recipient = HybridPublicKey.from_text((folder / "public.key").read_text(encoding="utf-8").strip())
    whole = hashlib.sha256()
    parts = []
    index = 0
    stream = sys.stdin.buffer
    while chunk := stream.read(CHUNK):
        index += 1
        whole.update(chunk)
        blob = seal(chunk, recipient, context=_ctx("part", index))
        name = f"part-{index:04d}.sealed"
        (folder / name).write_bytes(blob)
        parts.append({"name": name, "plain_bytes": len(chunk),
                      "sealed_sha256": hashlib.sha256(blob).hexdigest()})
    manifest = {"label": LABEL, "parts": len(parts), "plain_sha256": whole.hexdigest(),
                "plain_bytes": sum(p["plain_bytes"] for p in parts)}
    (folder / "manifest.sealed").write_bytes(seal(json.dumps(manifest).encode(), recipient, context=_ctx("manifest")))
    checksums = {"recipient_fingerprint": recipient.fingerprint(), "parts": parts}
    (folder / "checksums.json").write_text(json.dumps(checksums, indent=2) + "\n", encoding="utf-8")
    print(f"sealed {len(parts)} part(s), {manifest['plain_bytes']} bytes, key {recipient.fingerprint()}",
          file=sys.stderr)


def _private_from_stdin() -> HybridPrivateKey:
    return HybridPrivateKey.from_bytes(base64.b64decode(sys.stdin.buffer.read().strip()))


def _iter_plain(folder: Path, private: HybridPrivateKey):
    checksums = json.loads((folder / "checksums.json").read_text(encoding="utf-8"))
    manifest = json.loads(open_sealed((folder / "manifest.sealed").read_bytes(), private, context=_ctx("manifest")))
    if manifest["parts"] != len(checksums["parts"]):
        raise SystemExit("part count differs between manifest and checksums")
    whole = hashlib.sha256()
    for index, part in enumerate(checksums["parts"], start=1):
        blob = (folder / part["name"]).read_bytes()
        if hashlib.sha256(blob).hexdigest() != part["sealed_sha256"]:
            raise SystemExit(f"{part['name']}: sealed file was changed")
        plain = open_sealed(blob, private, context=_ctx("part", index))
        whole.update(plain)
        yield plain
    if whole.hexdigest() != manifest["plain_sha256"]:
        raise SystemExit("archive hash mismatch")


def verify(folder: Path) -> None:
    total = sum(len(p) for p in _iter_plain(folder, _private_from_stdin()))
    print(f"OK: every part decrypts, all hashes match ({total} bytes)")


def open_archive(folder: Path) -> None:
    for plain in _iter_plain(folder, _private_from_stdin()):
        sys.stdout.buffer.write(plain)


def main() -> None:
    if len(sys.argv) != 3 or sys.argv[1] not in ("keygen", "seal", "verify", "open"):
        raise SystemExit(__doc__)
    folder = Path(sys.argv[2])
    {"keygen": keygen, "seal": seal_stream, "verify": verify, "open": open_archive}[sys.argv[1]](folder)


if __name__ == "__main__":
    main()
