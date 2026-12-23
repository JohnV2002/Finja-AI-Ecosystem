"""
======================================================================
                        Communication Contract
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  communication_contract / drift.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 0.8.0
  Description: CM-DRIFT-001 - vendored jcomm copies must match the contract runtime.

  New in v0.8.0:
    - A changed __version__ line alone is no drift

  New in v0.7.0:
    - First version: Python package copies and JcommSigner.java are compared with
      the runtime shipped with this engine (project headers are ignored)

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License.

======================================================================
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from .models import Finding

ENGINE_ROOT = Path(__file__).resolve().parent.parent
RUNTIME_PY = ENGINE_ROOT / "runtime" / "python" / "jcomm"
RUNTIME_JAVA = ENGINE_ROOT / "runtime" / "java" / "de" / "jappshome" / "jcomm" / "JcommSigner.java"
RULE = "CM-DRIFT-001"
TITLE = "Vendored jcomm differs from the Communication Contract runtime"
# Folders that never hold the project's own vendored copy.
_SKIP = frozenset({".git", "node_modules", ".venv", "venv", "env", "__pycache__", "site-packages", "build",
                   "dist", "target", ".gradle", "Library", "Temp", "obj", "bin", ".pytest_cache"})
# A release bumps this line in every file; alone it is no difference in behaviour.
_VERSION_LINE = re.compile(r'^__version__\s*=.*$', re.MULTILINE)
_DOCSTRING = re.compile(r'\A\s*(?:#![^\n]*\n)?\s*(?:"""|\'\'\').*?(?:"""|\'\'\')\s*\n', re.DOTALL)


def _code(path: Path) -> str | None:
    """File text without its project header, line endings and trailing spaces normalised."""
    try:
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError):
        return None
    if path.suffix == ".py":
        text = _VERSION_LINE.sub("", _DOCSTRING.sub("", text, count=1))
    else:
        start = text.find("package ")
        text = text[start:] if start >= 0 else text
    return "\n".join(line.rstrip() for line in text.replace("\r\n", "\n").splitlines()).strip()


def _runtime_version() -> str:
    match = re.search(r'__version__\s*=\s*"([^"]+)"', (RUNTIME_PY / "__init__.py").read_text(encoding="utf-8"))
    return match.group(1) if match else "?"


def find_copies(root: Path) -> tuple[list[Path], list[Path]]:
    """Vendored jcomm Python packages and JcommSigner.java files below ``root``."""
    packages: list[Path] = []
    signers: list[Path] = []
    for current, dirs, files in os.walk(root):
        dirs[:] = [name for name in dirs if name not in _SKIP and not name.startswith(".")]
        here = Path(current)
        if here.name == "jcomm" and "signatures.py" in files:
            packages.append(here)
        if "JcommSigner.java" in files:
            signers.append(here / "JcommSigner.java")
    return packages, signers


def _finding(root: Path, path: Path, detail: str) -> Finding:
    rel = path.relative_to(root).as_posix()
    fix = (f"Copy the runtime of communication-contract (jcomm {_runtime_version()}) over this file and keep "
           "only your header; never patch a vendored copy.")
    return Finding(RULE, "high", rel, 1, TITLE, fix, detail)


def drift_findings(root: str | Path) -> list[Finding]:
    """CM-DRIFT-001 findings for every vendored copy that differs from the engine's runtime."""
    base = Path(root).expanduser().resolve()
    if base == ENGINE_ROOT or ENGINE_ROOT in base.parents or base in ENGINE_ROOT.parents:
        return []  # the engine itself, or a tree that contains it
    packages, signers = find_copies(base)
    findings: list[Finding] = []
    runtime_files = sorted(RUNTIME_PY.glob("*.py"))
    for package in packages:
        for source in runtime_files:
            copy = package / source.name
            if not copy.is_file():
                findings.append(_finding(base, copy, f"missing {source.name}"))
            elif _code(copy) != _code(source):
                findings.append(_finding(base, copy, f"{source.name} differs"))
    for signer in signers:
        if _code(signer) != _code(RUNTIME_JAVA):
            findings.append(_finding(base, signer, "JcommSigner.java differs"))
    return findings
