"""
======================================================================
                           Crypto Contract
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  crypto_contract / models.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 0.3.0
  Description: Rule, finding and project profile data models.

  New in v0.1.0:
    - Severity order, scanner rules, findings, secret verdicts, profiles

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License.

======================================================================
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any

SEVERITY_ORDER = {"critical": 4, "high": 3, "medium": 2, "low": 1}
BLOCKING = frozenset({"critical", "high"})


@dataclass(frozen=True)
class Rule:
    id: str
    severity: str
    title: str
    fix: str
    pattern: re.Pattern[str]
    extensions: frozenset[str] | None = None  # None = every scanned file type
    unless: re.Pattern[str] | None = None  # line is fine when this also matches
    redact: bool = False  # never print the matching line (secrets)


@dataclass
class Finding:
    rule: str
    severity: str
    path: str
    line: int
    title: str
    fix: str
    snippet: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class SecretFinding:
    path: str
    line: int
    name: str
    verdict: str  # ok | weak | placeholder | empty | reused | hygiene
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ProjectProfile:
    root: str
    project_id: str
    languages: list[str] = field(default_factory=list)
    crypto_libraries: list[str] = field(default_factory=list)
    data_store_hints: list[str] = field(default_factory=list)
    env_files: list[str] = field(default_factory=list)
    docker: bool = False
    contract: bool = False
    exempt: bool = False
    exemption_reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
