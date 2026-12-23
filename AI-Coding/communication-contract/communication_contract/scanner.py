"""
======================================================================
                        Communication Contract
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  communication_contract / scanner.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 0.8.0
  Description: Line scanner for CM-* rules with inline allows, reasoned
               exceptions, scan_exclude and changed-file gating.

  New in v0.7.0:
    - Go and PHP files are scanned; CM-DRIFT-001 runs on every scan
  New in v0.6.0:
    - compose files: published ports against listen (CM-PORT-001/002)
  New in v0.3.0:
    - skips test files; walk and rule selection split
  New in v0.2.0:
    - File-level rule conditions and next-line checks

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License.

======================================================================
"""

from __future__ import annotations

import fnmatch
import re
import subprocess
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any

from .compose import check_compose, is_compose
from .drift import drift_findings
from .models import SEVERITY_ORDER, Finding, Rule
from .rules import RULES, SCANNED

SKIP_DIRS = frozenset({
    ".git", ".hg", ".svn", "node_modules", ".venv", "venv", "env", "__pycache__", "dist", "build", ".idea",
    ".gradle", "site-packages", "vendor", "target", ".tox", ".mypy_cache", ".pytest_cache", ".ruff_cache",
    ".next", ".nuxt", "coverage", ".error_contract", ".github_contract", ".analytics_contract", ".crypto_contract",
    ".communication_contract", "Library", "Temp", "obj", "bin", ".android-build",
})
SKIP_FILE_PATTERNS = ("*.min.js", "*-lock.json", "package-lock.json", "*.lock", "*.map")
MAX_FILE_BYTES = 1_000_000
MAX_SNIPPET = 160
# Inline allow, reason required:  communication-contract: allow CM-SIG-001 end-user Firebase token
ALLOW_RE = re.compile(r"communication-contract:\s*allow\s+(?P<rule>CM-[A-Z]+-\d{3})\s+(?P<reason>\S.{2,})",
                      re.IGNORECASE)
COMMENT_START = ("#", "//", "--", ";", "*", "/*")
# Test code talks to fakes (example URLs, dummy tokens); it is not scanned.
TEST_DIRS = frozenset({"tests", "test", "__tests__", "spec", "testdata", "fixtures"})
TEST_FILES = ("test_*.py", "*_test.py", "*Test.java", "*Tests.java", "*Test.kt", "*.test.js", "*.test.ts",
              "*.spec.js", "*.spec.ts", "*Tests.cs", "conftest.py")


def _excluded(rel: str, patterns: Iterable[str]) -> bool:
    return any(fnmatch.fnmatch(rel, pattern) or fnmatch.fnmatch(rel, pattern.rstrip("/") + "/*")
               for pattern in patterns)


def _is_scanned(path: Path) -> bool:
    if any(fnmatch.fnmatch(path.name, pattern) for pattern in SKIP_FILE_PATTERNS + TEST_FILES):
        return False
    return path.suffix.lower() in SCANNED


def iter_files(root: Path, *, exclude: Iterable[str] = (), wanted=None) -> Iterator[Path]:
    """Files under root that are scanned (``wanted`` picks them; default: source files)."""
    wanted = wanted or _is_scanned
    exclude = list(exclude)
    stack = [root]
    while stack:
        current = stack.pop()
        try:
            entries = sorted(current.iterdir(), key=lambda p: p.name)
        except OSError:
            continue
        for entry in entries:
            rel = entry.relative_to(root).as_posix()
            if entry.is_dir():
                if _walk_into(entry, rel, exclude):
                    stack.append(entry)
            elif wanted(entry) and not _excluded(rel, exclude):
                yield entry


def _walk_into(entry: Path, rel: str, exclude: list[str]) -> bool:
    return entry.name not in SKIP_DIRS | TEST_DIRS and not entry.is_symlink() and not _excluded(rel, exclude)


def _next_code_line(lines: list[str], index: int) -> str:
    for candidate in lines[index + 1:index + 4]:
        if candidate.strip():
            return candidate
    return ""


def _matches(rule: Rule, lines: list[str], index: int) -> bool:
    line = lines[index]
    if not rule.pattern.search(line):
        return False
    if rule.unless is not None and rule.unless.search(line):
        return False
    return rule.next_line is None or bool(rule.next_line.search(_next_code_line(lines, index)))


def _snippet(line: str) -> str:
    text = line.strip()
    return text if len(text) <= MAX_SNIPPET else text[:MAX_SNIPPET - 3] + "..."


def _allowed(lines: list[str], index: int) -> set[str]:
    allowed = {m.group("rule").upper() for m in ALLOW_RE.finditer(lines[index])}
    if index > 0 and lines[index - 1].lstrip().startswith(COMMENT_START):
        allowed |= {m.group("rule").upper() for m in ALLOW_RE.finditer(lines[index - 1])}
    return allowed


def scan_file(path: Path, root: Path, rules: Iterable[Rule] = RULES) -> list[Finding]:
    try:
        if path.stat().st_size > MAX_FILE_BYTES:
            return []
        text = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return []
    active = [rule for rule in rules if _applies(rule, path.suffix.lower(), text)]
    if not active:
        return []
    rel = path.relative_to(root).as_posix()
    lines = text.splitlines()
    findings: list[Finding] = []
    for index, line in enumerate(lines):
        if len(line) > 4000 or line.lstrip().startswith(COMMENT_START):
            continue
        allowed = _allowed(lines, index)
        findings.extend(Finding(rule.id, rule.severity, rel, index + 1, rule.title, rule.fix, _snippet(line))
                        for rule in active if rule.id not in allowed and _matches(rule, lines, index))
    return findings


def _applies(rule: Rule, suffix: str, text: str) -> bool:
    """Whether a rule runs on this file at all (extension and whole-file conditions)."""
    return ((rule.extensions is None or suffix in rule.extensions)
            and (rule.file_requires is None or bool(rule.file_requires.search(text)))
            and (rule.file_unless is None or not rule.file_unless.search(text)))


def _listen_ports(contract: dict[str, Any]) -> dict[int, str] | None:
    """listen as port -> scope, or None when endpoint control does not apply (no contract, exempt)."""
    if not contract or contract.get("exempt") is True:
        return None
    listen = contract.get("listen") or []
    return {e["port"]: str(e.get("scope")) for e in listen
            if isinstance(e, dict) and isinstance(e.get("port"), int)} if isinstance(listen, list) else {}


def scan_compose_file(path: Path, root: Path, listen: dict[int, str]) -> list[Finding]:
    try:
        if path.stat().st_size > MAX_FILE_BYTES:
            return []
        text = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return []
    lines = text.splitlines()
    return check_compose(path.relative_to(root).as_posix(), text, listen,
                         lambda line: _allowed(lines, line - 1))


def _compose_wanted(path: Path) -> bool:
    return is_compose(path.name)


def apply_exceptions(findings: list[Finding], exceptions: Iterable[dict[str, Any]]) -> list[Finding]:
    usable = [e for e in exceptions if isinstance(e, dict) and str(e.get("reason", "")).strip()]
    return [finding for finding in findings
            if not any(e.get("rule") in (finding.rule, "*") and _excluded(finding.path, [str(e.get("path", ""))])
                       for e in usable)]


def scan_project(root: str | Path, *, contract: dict[str, Any] | None = None,
                 only: Iterable[str] | None = None) -> list[Finding]:
    """Scan a project. ``only`` limits the scan to these project-relative files."""
    base = Path(root).expanduser().resolve()
    contract = contract or {}
    exclude = [str(item.get("path")) for item in contract.get("scan_exclude", [])
               if isinstance(item, dict) and item.get("path") and str(item.get("reason", "")).strip()]
    listen = _listen_ports(contract)
    if only is None:
        files: Iterable[Path] = iter_files(base, exclude=exclude)
        composes: Iterable[Path] = iter_files(base, exclude=exclude, wanted=_compose_wanted) if listen is not None else ()
    else:
        files, composes = [], []
        for rel in only:
            candidate = (base / rel).resolve()
            try:
                rel_posix = candidate.relative_to(base).as_posix()
            except ValueError:
                continue
            if (not candidate.is_file() or _excluded(rel_posix, exclude)
                    or set(Path(rel_posix).parts) & (SKIP_DIRS | TEST_DIRS)):
                continue
            if _is_scanned(candidate):
                files.append(candidate)
            elif listen is not None and is_compose(candidate.name):
                composes.append(candidate)
    findings: list[Finding] = []
    for path in files:
        findings.extend(scan_file(path, base))
    for path in composes:
        findings.extend(scan_compose_file(path, base, listen or {}))
    findings.extend(drift_findings(base))  # always: a stale vendored jcomm is never "unchanged"
    findings = apply_exceptions(findings, contract.get("exceptions", []))
    findings.sort(key=lambda f: (-SEVERITY_ORDER[f.severity], f.path, f.line, f.rule))
    return findings


def changed_files(root: str | Path) -> list[str] | None:
    """Project-relative files changed against HEAD plus untracked files; None outside git."""
    base = Path(root).expanduser().resolve()
    try:
        top = subprocess.run(["git", "-c", "safe.directory=*", "rev-parse", "--show-toplevel"], cwd=base,
                             capture_output=True, text=True, timeout=30, check=True).stdout.strip()
        status = subprocess.run(["git", "-c", "safe.directory=*", "status", "--porcelain", "-uall", "--", "."],
                                cwd=base, capture_output=True, text=True, timeout=60, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    top_path = Path(top).resolve()
    result: list[str] = []
    for line in status.splitlines():
        if len(line) < 4 or line[:2].strip() == "D":
            continue
        name = line[3:].split(" -> ")[-1].strip().strip('"')
        try:
            result.append((top_path / name).resolve().relative_to(base).as_posix())
        except ValueError:
            continue
    return result
