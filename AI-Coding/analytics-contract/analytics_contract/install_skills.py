"""
======================================================================
                         Analytics Contract
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  analytics_contract / install_skills.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 1.4.0
  Description: Install Analytics Contract skills and always-active agent rules.

  New in v1.4.0:
    - ZCode (Z.ai): skill and AGENTS.md rules

  New in v1.0.0:
    - Installs shared guidance for Codex, Grok, and Claude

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
PACK = PLUGIN_ROOT / "skill-pack" / "analytics-contract"
BEGIN = "<!-- ANALYTICS_CONTRACT_BEGIN -->"
END = "<!-- ANALYTICS_CONTRACT_END -->"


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


ENGINES = ("codex", "grok", "claude", "kimi", "antigravity", "zcode")


def _kimi_skills(appdata: Path | None) -> Path:
    base = appdata or Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    return base / "kimi-desktop" / "daimon-share" / "daimon" / "skills"


def _install_antigravity(home: Path, rules: str) -> Path:
    """Antigravity: one global plugin = skill + always-on rule (rules/AGENTS.md)."""
    plugin = home / ".gemini" / "config" / "plugins" / "analytics-contract"
    if plugin.exists():
        shutil.rmtree(plugin)
    shutil.copytree(PACK, plugin / "skills" / "analytics-contract")
    (plugin / "rules").mkdir(parents=True)
    (plugin / "rules" / "AGENTS.md").write_text(rules, encoding="utf-8")
    manifest = '{\n  "name": "analytics-contract",\n  "author": "J. Apps"\n}\n'
    (plugin / "plugin.json").write_text(manifest, encoding="utf-8")
    return plugin


def _missing(engine: str, home: Path, appdata: Path | None) -> bool:
    if engine == "kimi":
        return not _kimi_skills(appdata).parent.is_dir()
    if engine == "antigravity":
        return not (home / ".gemini").is_dir()
    if engine == "zcode":
        return not (home / ".zcode").is_dir()
    return False


def install_skills(home: Path | None = None, engines: tuple[str, ...] = ("codex", "grok", "claude"),
                   appdata: Path | None = None, skip_missing: bool = False) -> dict[str, Any]:
    """Copy the skill pack and upsert the always-active block for the chosen engines.

    Kimi Desktop only loads skills from its skills folder; it has no global rules
    file, so the always-active text is added through Kimi's own settings.
    Antigravity gets a global plugin with the skill and the always-on rule.
    ZCode (Z.ai) reads ~/.zcode/skills and ~/.zcode/AGENTS.md.
    skip_missing leaves out Kimi, Antigravity and ZCode when the app is not installed.
    """
    home = home or Path.home()
    unknown = sorted(set(engines) - set(ENGINES))
    if unknown:
        raise ValueError(f"Unknown engines: {', '.join(unknown)} "
                         f"(choose from {', '.join(ENGINES)})")
    skipped = sorted(e for e in engines if skip_missing and _missing(e, home, appdata))
    engines = tuple(e for e in engines if e not in skipped)
    skill_dirs = {
        "codex": home / ".codex" / "skills",
        "grok": home / ".grok" / "skills",
        "claude": home / ".claude" / "skills",
        "kimi": _kimi_skills(appdata),
        "zcode": home / ".zcode" / "skills",
    }
    rule_files = {
        "codex": home / ".codex" / "AGENTS.md",
        "grok": home / ".grok" / "AGENTS.md",
        "claude": home / ".claude" / "CLAUDE.md",
        "zcode": home / ".zcode" / "AGENTS.md",
    }
    destinations = {engine: skill_dirs[engine] / "analytics-contract" for engine in engines if engine in skill_dirs}
    for destination in destinations.values():
        if destination.exists():
            shutil.rmtree(destination)
        shutil.copytree(PACK, destination)
    rules = (PACK / "ALWAYS_ACTIVE.md").read_text(encoding="utf-8")
    globals_result: dict[str, str] = {}
    for engine in engines:
        if engine in rule_files:
            globals_result[engine] = _upsert(rule_files[engine], rules)
        elif engine == "antigravity":
            destinations[engine] = _install_antigravity(home, rules)
            globals_result[engine] = "plugin (skill + always-on rule)"
        else:
            globals_result[engine] = "skill only (add ALWAYS_ACTIVE.md via the app's custom instructions)"
    state = home / ".analytics_contract"
    state.mkdir(parents=True, exist_ok=True)
    (state / "ENGINE_ROOT.txt").write_text(str(PLUGIN_ROOT) + os.linesep, encoding="utf-8")
    return {
        "version": __version__,
        "engine_root": str(PLUGIN_ROOT),
        "skills": {key: str(value) for key, value in destinations.items()},
        "globals": globals_result,
        "skipped": skipped,
    }
