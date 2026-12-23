"""
======================================================================
                           Communication Contract
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  communication_contract / install_skills.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 0.8.0
  Description: Install Communication Contract skills and always-active agent rules.

  New in v0.8.0:
    - ZCode (Z.ai): skill, AGENTS.md rules and hooks in its config.json

  New in v0.7.0:
    - Installs the communication gate hooks (edited files, Stop) for Claude Code, Codex and Grok

  New in v0.2.0:
    - Skill pack and always-active block for Codex, Grok, Claude, Kimi

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License.

======================================================================
"""

from __future__ import annotations

import json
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


ENGINES = ("codex", "grok", "claude", "kimi", "antigravity", "zcode")


def _kimi_skills(appdata: Path | None) -> Path:
    base = appdata or Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    return base / "kimi-desktop" / "daimon-share" / "daimon" / "skills"


def _install_antigravity(home: Path, rules: str) -> Path:
    """Antigravity: one global plugin = skill + always-on rule (rules/AGENTS.md)."""
    plugin = home / ".gemini" / "config" / "plugins" / "communication-contract"
    if plugin.exists():
        shutil.rmtree(plugin)
    shutil.copytree(PACK, plugin / "skills" / "communication-contract")
    (plugin / "rules").mkdir(parents=True)
    (plugin / "rules" / "AGENTS.md").write_text(rules, encoding="utf-8")
    manifest = '{\n  "name": "communication-contract",\n  "author": "J. Apps"\n}\n'
    (plugin / "plugin.json").write_text(manifest, encoding="utf-8")
    return plugin


HOOK_MARK = "communication_contract.hooks_runner"
HOOK_EVENTS = {
    # engine: ((event, matcher, argument, timeout), ...)
    "claude": (("PostToolUse", "Edit|Write|MultiEdit|NotebookEdit", "post_tool_use", 15), ("Stop", "", "stop", 120)),
    "codex": (("PostToolUse", "apply_patch|Edit|Write", "post_tool_use", 15), ("Stop", "", "stop", 120)),
    "grok": (("PostToolUse", "Write|Edit|MultiEdit|search_replace|write|str_replace", "post_tool_use", 15),
             ("Stop", "", "stop", 120)),
    "zcode": (("PostToolUse", "Write|Edit|ApplyPatch", "post_tool_use", 15), ("Stop", "", "stop", 120)),
}


def _hook_command(argument: str) -> str:
    return f"python -m {HOOK_MARK} {argument}"


def _handler(engine: str, argument: str, timeout: int) -> dict[str, Any]:
    if engine == "zcode":  # argument vector: no shell, so no quoting differences on Windows
        return {"type": "process", "command": "python", "args": ["-m", HOOK_MARK, argument],
                "timeoutMs": timeout * 1000}
    return {"type": "command", "command": _hook_command(argument), "timeout": timeout}


def _is_ours(handler: dict[str, Any]) -> bool:
    return HOOK_MARK in " ".join(str(handler.get(key, "")) for key in ("command", "commandWindows", "args"))


def merge_hooks(path: Path, engine: str) -> str:
    """Add the communication hooks to a hooks JSON file; only earlier Communication Contract handlers are replaced.

    Every other key and every other tool's hook stays. A file that is not a JSON
    object is left untouched and reported.
    """
    data: Any = {}
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig") or "{}")
        except json.JSONDecodeError:
            return "skipped: not valid JSON"
    if not isinstance(data, dict) or not isinstance(data.setdefault("hooks", {}), dict):
        return "skipped: not a hooks object"
    hooks, status = data["hooks"], "merged"
    if engine == "zcode":
        # ZCode nests the events and runs config hooks only with enabled=true; an explicit false is the user's choice.
        if hooks.setdefault("enabled", True) is not True:
            status = "merged, but hooks.enabled is false in ZCode's config.json: hooks do not run"
        hooks = hooks.setdefault("events", {})
        if not isinstance(hooks, dict):
            return "skipped: not a hooks object"
    for event, matcher, argument, timeout in HOOK_EVENTS[engine]:
        kept = []
        for group in hooks.get(event) or []:
            handlers = [h for h in group.get("hooks") or [] if not _is_ours(h)]
            if handlers:
                kept.append({**group, "hooks": handlers})
        ours: dict[str, Any] = {"hooks": [_handler(engine, argument, timeout)]}
        if matcher:
            ours = {"matcher": matcher, **ours}
        hooks[event] = kept + [ours]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return status


def _hook_files(home: Path) -> dict[str, Path]:
    return {
        "claude": home / ".claude" / "settings.json",
        "codex": home / ".codex" / "hooks.json",
        "grok": home / ".grok" / "hooks" / "communication-contract.json",
        "zcode": home / ".zcode" / "cli" / "config.json",
    }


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
    destinations = {engine: skill_dirs[engine] / "communication-contract" for engine in engines if engine in skill_dirs}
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
    hook_files = _hook_files(home)
    hooks_result = {engine: merge_hooks(hook_files[engine], engine) for engine in engines if engine in hook_files}
    state = home / ".communication_contract"
    state.mkdir(parents=True, exist_ok=True)
    (state / "ENGINE_ROOT.txt").write_text(str(PLUGIN_ROOT) + os.linesep, encoding="utf-8")
    return {
        "version": __version__,
        "engine_root": str(PLUGIN_ROOT),
        "skills": {key: str(value) for key, value in destinations.items()},
        "globals": globals_result,
        "hooks": hooks_result,
        "skipped": skipped,
    }
