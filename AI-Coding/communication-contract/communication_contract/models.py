"""
======================================================================
                        Communication Contract
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  communication_contract / models.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 0.6.0
  Description: Rule, finding and project profile data models.

  New in v0.2.0:
    - Line rules with file-level conditions and next-line checks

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
    unless: re.Pattern[str] | None = None  # the line is fine when this also matches
    file_requires: re.Pattern[str] | None = None  # only files whose text matches
    file_unless: re.Pattern[str] | None = None  # skip files whose text matches
    next_line: re.Pattern[str] | None = None  # the next non-empty line must match too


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
class ProjectProfile:
    root: str
    project_id: str
    languages: list[str] = field(default_factory=list)
    serves_http: list[str] = field(default_factory=list)  # frameworks that answer requests
    calls_http: list[str] = field(default_factory=list)  # clients that make requests
    contract: bool = False
    exempt: bool = False
    exemption_reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
