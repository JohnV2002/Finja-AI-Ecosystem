"""
======================================================================
                           Communication Contract
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  communication_contract / install_skills.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 0.3.0
  Description: Install Communication Contract skills and always-active agent rules.

  New in v0.2.0:
    - Skill pack and always-active block for Codex, Grok, Claude, Kimi

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License.

======================================================================
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Any

from . import __version__

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
PACK = PLUGIN_ROOT / "skill-pack" / "communication-contract"
BEGIN = "<!-- COMMUNICATION_CONTRACT_BEGIN -->"
END = "<!-- COMMUNICATION_CONTRACT_END -->"


def _upsert(path: Path, block: str) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = path.read_text(encoding="utf-8-sig", errors="ignore") if path.is_file() else ""
    marked = f"{BEGIN}\n{block.rstrip()}\n{END}"
    if BEGIN in text and END in text:
        start = text.index(BEGIN)
        finish = text.index(END, start) + len(END)
        text = text[:start].rstrip() + "\n\n" + marked + text[finish:]
        status = "updated"
    else:
        text = text.rstrip() + ("\n\n" if text.strip() else "") + marked + "\n"
        status = "added"
    path.write_text(text, encoding="utf-8")
    return status


ENGINES = ("codex", "grok", "claude", "kimi")


def _kimi_skills(appdata: Path | None) -> Path:
    base = appdata or Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    return base / "kimi-desktop" / "daimon-share" / "daimon" / "skills"


def install_skills(home: Path | None = None, engines: tuple[str, ...] = ("codex", "grok", "claude"),
                   appdata: Path | None = None) -> dict[str, Any]:
    """Copy the skill pack and upsert the always-active block for the chosen engines.

    Kimi Desktop only loads skills from its skills folder; it has no global rules
    file, so the always-active text is added through Kimi's own settings.
    """
    home = home or Path.home()
    unknown = sorted(set(engines) - set(ENGINES))
    if unknown:
        raise ValueError(f"Unknown engines: {', '.join(unknown)} (choose from {', '.join(ENGINES)})")
    skill_dirs = {
        "codex": home / ".codex" / "skills",
        "grok": home / ".grok" / "skills",
        "claude": home / ".claude" / "skills",
        "kimi": _kimi_skills(appdata),
    }
    rule_files = {
        "codex": home / ".codex" / "AGENTS.md",
        "grok": home / ".grok" / "AGENTS.md",
        "claude": home / ".claude" / "CLAUDE.md",
    }
    destinations = {engine: skill_dirs[engine] / "communication-contract" for engine in engines}
    for destination in destinations.values():
        if destination.exists():
            shutil.rmtree(destination)
        shutil.copytree(PACK, destination)

    rules = (PACK / "ALWAYS_ACTIVE.md").read_text(encoding="utf-8")
    globals_result = {engine: _upsert(rule_files[engine], rules) if engine in rule_files
                      else "skill only (add ALWAYS_ACTIVE.md via the app's custom instructions)"
                      for engine in engines}
    state = home / ".communication_contract"
    state.mkdir(parents=True, exist_ok=True)
    (state / "ENGINE_ROOT.txt").write_text(str(PLUGIN_ROOT) + os.linesep, encoding="utf-8")
    return {
        "version": __version__,
        "engine_root": str(PLUGIN_ROOT),
        "skills": {key: str(value) for key, value in destinations.items()},
        "globals": globals_result,
    }
