"""
======================================================================
                         GitHub Contract
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  github-contract / manifests
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 1.4.1
  Description: Package versions in build manifests (pyproject, Cargo,
               package.json, Gradle) for the module-wide version check.

  New in v1.4.0:
    - First release: pyproject.toml, Cargo.toml, package.json,
      gradle.properties, build.gradle(.kts)

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License.

======================================================================
"""

from __future__ import annotations

import json
import re
from pathlib import Path

SEMVER = r"(\d+\.\d+\.\d+)"
_TOML_SECTION = re.compile(r"^\s*\[([^\]]+)\]\s*$")
_TOML_VERSION = re.compile(rf"^\s*version\s*=\s*[\"']{SEMVER}[\"']")
_GRADLE_PROPERTIES = re.compile(rf"^\s*version\s*[=:]\s*{SEMVER}\s*$")
_GRADLE_BUILD = re.compile(rf"^\s*version\s*=?\s*[\"']{SEMVER}[\"']")
PACKAGE_SECTIONS = frozenset({"project", "package", "tool.poetry"})

MANIFEST_NAMES = frozenset({"pyproject.toml", "cargo.toml", "package.json", "gradle.properties",
                            "build.gradle", "build.gradle.kts"})


def _toml_version(text: str) -> tuple[str, int] | None:
    """version = "x.y.z" inside [project], [package] or [tool.poetry]."""
    section = ""
    for number, line in enumerate(text.splitlines(), start=1):
        header = _TOML_SECTION.match(line)
        if header:
            section = header.group(1).strip()
            continue
        match = _TOML_VERSION.match(line) if section in PACKAGE_SECTIONS else None
        if match:
            return match.group(1), number
    return None


def _json_version(text: str) -> tuple[str, int] | None:
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return None
    version = str(data.get("version") or "") if isinstance(data, dict) else ""
    if not re.fullmatch(SEMVER, version):
        return None
    match = re.search(r'"version"\s*:', text)
    return version, (text.count("\n", 0, match.start()) + 1) if match else 0


def _line_version(text: str, pattern: re.Pattern[str]) -> tuple[str, int] | None:
    for number, line in enumerate(text.splitlines(), start=1):
        match = pattern.match(line)
        if match:
            return match.group(1), number
    return None


def manifest_version(path: Path, text: str) -> tuple[str, int] | None:
    """(version, line) a manifest declares for its package, or None."""
    name = path.name.lower()
    if name in ("pyproject.toml", "cargo.toml"):
        return _toml_version(text)
    if name == "package.json":
        return _json_version(text)
    if name == "gradle.properties":
        return _line_version(text, _GRADLE_PROPERTIES)
    if name.startswith("build.gradle"):
        return _line_version(text, _GRADLE_BUILD)
    return None
