"""
======================================================================
                         GitHub Contract
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  github-contract / manifests
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 1.4.0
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
_TOML_PACKAGE = re.compile(r"(?ms)^\[(?:project|package|tool\.poetry)\]\s*$(.*?)(?=^\[|\Z)")
_TOML_VERSION = re.compile(rf"(?m)^\s*version\s*=\s*[\"']{SEMVER}[\"']")
_GRADLE_PROPERTIES = re.compile(rf"(?m)^\s*version\s*[=:]\s*{SEMVER}\s*$")
_GRADLE_BUILD = re.compile(rf"(?m)^\s*version\s*=?\s*[\"']{SEMVER}[\"']")

MANIFEST_NAMES = frozenset({"pyproject.toml", "cargo.toml", "package.json", "gradle.properties",
                            "build.gradle", "build.gradle.kts"})


def manifest_version(path: Path, text: str) -> tuple[str, int] | None:
    """(version, line) a manifest declares for its package, or None."""
    name = path.name.lower()
    if name in ("pyproject.toml", "cargo.toml"):
        for section in _TOML_PACKAGE.finditer(text):
            match = _TOML_VERSION.search(section.group(1))
            if match:
                return match.group(1), text.count("\n", 0, section.start(1) + match.start()) + 1
        return None
    if name == "package.json":
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            return None
        version = str(data.get("version") or "") if isinstance(data, dict) else ""
        if not re.fullmatch(SEMVER, version):
            return None
        match = re.search(r'"version"\s*:', text)
        return version, (text.count("\n", 0, match.start()) + 1) if match else 0
    pattern = _GRADLE_PROPERTIES if name == "gradle.properties" else _GRADLE_BUILD if name.startswith("build.gradle") else None
    match = pattern.search(text) if pattern else None
    return (match.group(1), text.count("\n", 0, match.start()) + 1) if match else None
