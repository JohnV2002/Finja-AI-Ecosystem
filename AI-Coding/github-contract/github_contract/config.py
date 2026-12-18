"""
======================================================================
                         GitHub Contract
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  github-contract / config
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 1.4.1
  Description: github_contract.json: reasoned scan exclusions and rule
               exceptions, plus inline allows with a reason.

  New in v1.4.0:
    - scan_exclude and exceptions, each entry needs a reason
    - inline allow: "github-contract: allow <rule> <reason>"

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License.

======================================================================
"""

from __future__ import annotations

import fnmatch
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .models import Finding

CONFIG_FILE = "github_contract.json"
# Same line, or a comment line right above:  # github-contract: allow lan_address test data for the classifier
ALLOW_RE = re.compile(r"github-contract:\s*allow\s+(?P<rule>[a-z_]+)\s+(?P<reason>\S.{2,})", re.IGNORECASE)
COMMENT_START = ("#", "//", "--", ";", "*", "/*", "<!--", "@REM", "rem ")


@dataclass
class ContractConfig:
    scan_exclude: list[str] = field(default_factory=list)
    exceptions: list[tuple[str, str]] = field(default_factory=list)  # (rule or "*", path glob)
    problems: list[Finding] = field(default_factory=list)


def _matches(rel: str, pattern: str) -> bool:
    pattern = pattern.strip().replace("\\", "/")
    return fnmatch.fnmatch(rel, pattern) or fnmatch.fnmatch(rel, pattern.rstrip("/") + "/*")


def load_config(root: Path) -> ContractConfig:
    """Read github_contract.json; entries without a reason are refused and reported."""
    config = ContractConfig()
    target = root / CONFIG_FILE
    if not target.is_file():
        return config
    try:
        data: Any = json.loads(target.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        config.problems.append(Finding("invalid_config", "high", CONFIG_FILE, 0,
                                       f"{CONFIG_FILE} is not valid JSON ({type(exc).__name__})",
                                       "Fix the file; nothing in it applies until it parses."))
        return config
    if not isinstance(data, dict):
        data = {}
    for path, _rule in _entries(data, "scan_exclude", config):
        config.scan_exclude.append(path)
    for path, rule in _entries(data, "exceptions", config):
        config.exceptions.append((rule, path))
    return config


def _entries(data: dict[str, Any], key: str, config: ContractConfig) -> list[tuple[str, str]]:
    """(path, rule) of every reasoned entry; entries without path or reason are reported."""
    items = data.get(key, [])
    result: list[tuple[str, str]] = []
    for index, item in enumerate(items if isinstance(items, list) else []):
        entry = item if isinstance(item, dict) else {}
        path = str(entry.get("path", "")).strip()
        reason = str(entry.get("reason", "")).strip()
        if path and len(reason) >= 3:
            result.append((path, str(entry.get("rule") or "*")))
            continue
        config.problems.append(Finding(f"invalid_{key}", "high", CONFIG_FILE, 0,
                                       f"{key}[{index}] needs a path and a reason; it is ignored",
                                       'Add {"path": "<glob>", "reason": "<why>"}.'))
    return result


def excluded(rel: str, config: ContractConfig) -> bool:
    return any(_matches(rel, pattern) for pattern in config.scan_exclude)


def apply_exceptions(findings: list[Finding], config: ContractConfig) -> list[Finding]:
    return [f for f in findings
            if not any(rule in ("*", f.rule) and _matches(f.path, path) for rule, path in config.exceptions)]


def inline_allowed(lines: list[str], index: int) -> set[str]:
    """Rules allowed for line ``index`` (0-based), with a reason, on it or on a comment line above."""
    allowed = {m.group("rule").lower() for m in ALLOW_RE.finditer(lines[index])}
    if index > 0 and lines[index - 1].lstrip().lower().startswith(tuple(s.lower() for s in COMMENT_START)):
        allowed |= {m.group("rule").lower() for m in ALLOW_RE.finditer(lines[index - 1])}
    return allowed
