"""
======================================================================
                           Crypto Contract
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  crypto_contract / scanner.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 0.5.0
  Description: Source scanner applying rules, inline allows and contract exceptions.

  New in v0.1.0:
    - File walking, per-line rules, reasoned allows/exceptions, changed-file mode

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

from .models import SEVERITY_ORDER, Finding, Rule
from .rules import EXTRA, RULES, SCANNED, SCANNED_NAMES, looks_secret

SKIP_DIRS = frozenset({
    ".git", ".hg", ".svn", "node_modules", ".venv", "venv", "env", "__pycache__", "dist", "build", ".idea",
    ".gradle", "site-packages", "vendor", "target", ".tox", ".mypy_cache", ".pytest_cache", ".ruff_cache",
    ".next", ".nuxt", "coverage", ".error_contract", ".github_contract", ".analytics_contract", ".crypto_contract",
    "Library", "Temp", "obj", "bin", ".android-build",
})
SKIP_FILE_PATTERNS = ("*.min.js", "*-lock.json", "package-lock.json", "*.lock", "*.map")
MAX_FILE_BYTES = 1_000_000
MAX_SNIPPET = 160
# Inline allow, reason required:  crypto-contract: allow CC-HASH-001 legacy checksum of public files
ALLOW_RE = re.compile(r"crypto-contract:\s*allow\s+(?P<rule>CC-[A-Z]+-\d{3})\s+(?P<reason>\S.{2,})", re.IGNORECASE)


def _excluded(rel: str, patterns: Iterable[str]) -> bool:
    return any(fnmatch.fnmatch(rel, pattern) or fnmatch.fnmatch(rel, pattern.rstrip("/") + "/*")
               for pattern in patterns)


def iter_files(root: Path, *, exclude: Iterable[str] = ()) -> Iterator[Path]:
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
                if entry.name not in SKIP_DIRS and not entry.is_symlink() and not _excluded(rel, exclude):
                    stack.append(entry)
                continue
            if not _is_scanned(entry) or _excluded(rel, exclude):
                continue
            yield entry


def _is_scanned(path: Path) -> bool:
    if any(fnmatch.fnmatch(path.name, pattern) for pattern in SKIP_FILE_PATTERNS):
        return False
    return path.suffix.lower() in SCANNED or path.name in SCANNED_NAMES


def _rule_applies(rule: Rule, path: Path) -> bool:
    return rule.extensions is None or path.suffix.lower() in rule.extensions


def _matches(rule: Rule, line: str) -> bool:
    match = rule.pattern.search(line)
    if not match:
        return False
    if rule.unless is not None and rule.unless.search(line):
        return False
    extra = EXTRA.get(rule.id)
    if extra is None:
        return True
    if extra.also is not None and not extra.also.search(line):
        return False
    if extra.value_group is not None:
        value = match.groupdict().get(extra.value_group) or ""
        if not looks_secret(value):
            return False
    if extra.max_number is not None:
        number = match.groupdict().get("n")
        if number is None or int(number) >= extra.max_number:
            return False
    if extra.check is not None and not extra.check(line):
        return False
    return True


def _snippet(rule: Rule, line: str) -> str:
    if rule.redact:
        return "[redacted]"
    text = line.strip()
    return text if len(text) <= MAX_SNIPPET else text[:MAX_SNIPPET - 3] + "..."


def scan_file(path: Path, root: Path, rules: Iterable[Rule] = RULES) -> list[Finding]:
    try:
        if path.stat().st_size > MAX_FILE_BYTES:
            return []
        text = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return []
    rel = path.relative_to(root).as_posix()
    active = [rule for rule in rules if _rule_applies(rule, path)]
    findings: list[Finding] = []
    lines = text.splitlines()
    for number, line in enumerate(lines, start=1):
        if len(line) > 4000:  # minified or generated content
            continue
        allowed = {m.group("rule").upper() for m in ALLOW_RE.finditer(line)}
        if number > 1:  # an allow comment on its own line covers the next line
            allowed |= {m.group("rule").upper() for m in ALLOW_RE.finditer(lines[number - 2])
                        if lines[number - 2].lstrip().startswith(("#", "//", "--", ";", "*", "REM", "rem"))}
        for rule in active:
            if rule.id in allowed or not _matches(rule, line):
                continue
            findings.append(Finding(rule.id, rule.severity, rel, number, rule.title, rule.fix, _snippet(rule, line)))
    return findings


def apply_exceptions(findings: list[Finding], exceptions: Iterable[dict[str, Any]]) -> list[Finding]:
    usable = [e for e in exceptions if isinstance(e, dict) and str(e.get("reason", "")).strip()]
    kept = []
    for finding in findings:
        if any(e.get("rule") in (finding.rule, "*") and _excluded(finding.path, [str(e.get("path", ""))])
               for e in usable):
            continue
        kept.append(finding)
    return kept


def scan_project(root: str | Path, *, contract: dict[str, Any] | None = None,
                 only: Iterable[str] | None = None) -> list[Finding]:
    """Scan a project. ``only`` limits the scan to these project-relative files."""
    base = Path(root).expanduser().resolve()
    contract = contract or {}
    exclude = [str(item.get("path")) for item in contract.get("scan_exclude", [])
               if isinstance(item, dict) and item.get("path") and str(item.get("reason", "")).strip()]
    if only is None:
        files: Iterable[Path] = iter_files(base, exclude=exclude)
    else:
        files = []
        for rel in only:
            candidate = (base / rel).resolve()
            try:
                rel_posix = candidate.relative_to(base).as_posix()
            except ValueError:
                continue
            if (candidate.is_file() and _is_scanned(candidate) and not _excluded(rel_posix, exclude)
                    and not set(Path(rel_posix).parts) & SKIP_DIRS):
                files.append(candidate)
    findings: list[Finding] = []
    for path in files:
        findings.extend(scan_file(path, base))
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
        absolute = (top_path / name).resolve()
        try:
            result.append(absolute.relative_to(base).as_posix())
        except ValueError:
            continue
    return result
