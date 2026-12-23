"""
======================================================================
                         Error Contract
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  error_contract/install_skills.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 1.7.0
  Description:
    Install skills, ALWAYS ACTIVE rules, and lifecycle hooks for agents.

  New in v1.7.0:
    • ZCode (Z.ai): skill, AGENTS.md rules and hooks in its config.json

  New in v1.6.1:
    • Codex hooks.json is always merged, other contracts' handlers stay

  New in v1.6.0:
    • Claude Code hooks merged into ~/.claude/settings.json

  New in v1.0.0:
    • Production release packaging for public GitHub
    • Cross-project engine, ambient hooks, global code ledger
    • See repository README.md / INSTALL.md / AMBIENT.md

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License.

======================================================================
"""

from __future__ import annotations

import json
import os
import re
import shutil
from pathlib import Path
from typing import Any


PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SKILL_SRC = PLUGIN_ROOT / "skill-pack" / "error-contract"
ALWAYS_ACTIVE_SRC = SKILL_SRC / "ALWAYS_ACTIVE.md"
RULES_SRC = SKILL_SRC / "rules" / "error-contract.md"
HOOKS_TEMPLATE = PLUGIN_ROOT / "hooks" / "error-contract.json"

BEGIN = "<!-- ERROR_CONTRACT_BEGIN -->"
END = "<!-- ERROR_CONTRACT_END -->"


def _home() -> Path:
    return Path.home()


ENGINES = ("grok", "codex", "claude", "kimi", "antigravity", "zcode")
# Antigravity tool names for file edits (write_to_file, replace_file_content, ...)
AGY_EDIT_MATCHER = ".*(write|edit|replace|patch|code_action).*"


def _kimi_skills_root() -> Path:
    """Kimi Desktop: its Kimi Code runtime loads this folder (extra_skill_dirs)."""
    appdata = os.environ.get("APPDATA") or str(_home() / "AppData" / "Roaming")
    return Path(appdata) / "kimi-desktop" / "daimon-share" / "daimon" / "skills"


def _antigravity_config() -> Path:
    """Antigravity global customization root (plugins/<name>/ with rules, skills, hooks)."""
    return _home() / ".gemini" / "config"


def target_dirs() -> dict[str, Path]:
    return {
        "grok": _home() / ".grok" / "skills" / "error-contract",
        "codex": _home() / ".codex" / "skills" / "error-contract",
        "claude": _home() / ".claude" / "skills" / "error-contract",
        "kimi": _kimi_skills_root() / "error-contract",
        "zcode": _home() / ".zcode" / "skills" / "error-contract",
    }


def _engine_missing(name: str) -> bool:
    """Optional desktop engines are skipped when the app is not installed."""
    if name == "kimi":
        return not _kimi_skills_root().parent.is_dir()
    if name == "antigravity":
        return not _antigravity_config().parent.is_dir()
    if name == "zcode":
        return not (_home() / ".zcode").is_dir()
    return False


def _copy_tree(src: Path, dst: Path) -> list[str]:
    written: list[str] = []
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(src, dst)
    for p in dst.rglob("*"):
        if p.is_file():
            written.append(str(p))
    return written


def always_active_block(engine_root: str) -> str:
    if ALWAYS_ACTIVE_SRC.is_file():
        text = ALWAYS_ACTIVE_SRC.read_text(encoding="utf-8-sig")
    else:
        text = f"""{BEGIN}
# Error Contract - ALWAYS ACTIVE
ENGINE_ROOT: __ENGINE_ROOT__
Never print/console.log errors. resolve -> onboard -> structured PREFIX-xxx.
{END}
"""
    return text.replace("__ENGINE_ROOT__", engine_root).strip() + "\n"


def upsert_marked_section(path: Path, block: str) -> str:
    """Insert or replace the ERROR_CONTRACT marked section. Always updates."""
    path.parent.mkdir(parents=True, exist_ok=True)
    block = block.strip() + "\n"
    if not path.is_file():
        path.write_text(block, encoding="utf-8")
        return "wrote"

    text = path.read_text(encoding="utf-8-sig", errors="ignore")
    # Prefer HTML markers
    pattern = re.compile(
        re.escape(BEGIN) + r".*?" + re.escape(END),
        re.DOTALL,
    )
    # Use callable replacement - block paths contain Windows backslashes
    # which re.sub would treat as invalid escape sequences.
    def _repl(_m: re.Match[str]) -> str:
        return block.rstrip()

    if pattern.search(text):
        new_text = pattern.sub(_repl, text)
        if not new_text.endswith("\n"):
            new_text += "\n"
        path.write_text(new_text, encoding="utf-8")
        return "updated"

    # Legacy section without markers (first install from older pointer)
    legacy = re.compile(
        r"(?ms)^## Error Contract \(global\).*?(?=(?:^## )|\Z)"
    )
    if legacy.search(text):
        new_text = legacy.sub(_repl, text)
        path.write_text(new_text.rstrip() + "\n", encoding="utf-8")
        return "replaced-legacy"

    path.write_text(text.rstrip() + "\n\n" + block, encoding="utf-8")
    return "appended"


def install_grok_rules(engine_root: str) -> dict[str, str]:
    """~/.grok/rules/*.md is always scanned into context (stronger than skills)."""
    rules_dir = _home() / ".grok" / "rules"
    rules_dir.mkdir(parents=True, exist_ok=True)
    dst = rules_dir / "error-contract.md"
    if RULES_SRC.is_file():
        text = RULES_SRC.read_text(encoding="utf-8-sig")
    else:
        text = "# Error Contract\nUse structured PREFIX-xxx errors. Run error-contract preflight.\n"
    text = text.replace("__ENGINE_ROOT__", engine_root)
    dst.write_text(text, encoding="utf-8")
    # Claude rules dir if present/compat
    claude_rules = _home() / ".claude" / "rules"
    claude_rules.mkdir(parents=True, exist_ok=True)
    cdst = claude_rules / "error-contract.md"
    cdst.write_text(text, encoding="utf-8")
    return {"grok": str(dst), "claude": str(cdst)}


def _write_hook_launcher(dir_path: Path, engine_root: str, name: str = "error-contract-hook.cmd") -> Path:
    dir_path.mkdir(parents=True, exist_ok=True)
    launcher = dir_path / name
    # Prefer `py -3` on Windows when available via PATH; fall back to python
    launcher.write_text(
        f"""@echo off
set "PYTHONPATH={engine_root};%PYTHONPATH%"
where py >nul 2>&1 && (
  py -3 -m error_contract.hooks_runner %*
  exit /b %ERRORLEVEL%
)
python -m error_contract.hooks_runner %*
exit /b %ERRORLEVEL%
""",
        encoding="utf-8",
    )
    return launcher


def install_grok_hooks(engine_root: str) -> dict[str, str]:
    """Grok global hooks: SessionStart / PostToolUse / Stop."""
    hooks_dir = _home() / ".grok" / "hooks"
    hooks_dir.mkdir(parents=True, exist_ok=True)
    if HOOKS_TEMPLATE.is_file():
        raw = HOOKS_TEMPLATE.read_text(encoding="utf-8-sig")
    else:
        raw = "{}"
    raw = raw.replace("__ENGINE_ROOT__", engine_root.replace("\\", "\\\\"))
    launcher = _write_hook_launcher(hooks_dir, engine_root)
    data = json.loads(raw) if raw.strip() else {"hooks": {}}
    for event, groups in list((data.get("hooks") or {}).items()):
        for group in groups:
            for h in group.get("hooks") or []:
                if h.get("type") == "command":
                    arg = {
                        "SessionStart": "session_start",
                        "PostToolUse": "post_tool_use",
                        "Stop": "stop",
                    }.get(event, event.lower())
                    h["command"] = f'"{launcher}" {arg}'
                    h.pop("env", None)
    dst = hooks_dir / "error-contract.json"
    dst.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return {"hooks_json": str(dst), "launcher": str(launcher)}


CLAUDE_HOOK_EVENTS = (
    ("SessionStart", "startup|resume|clear|compact", "session_start", 45),
    ("PostToolUse", "Edit|Write|MultiEdit|NotebookEdit", "post_tool_use", 15),
    ("Stop", "", "stop", 120),
)


def _claude_hook_command(engine_root: str, arg: str) -> str:
    if os.name == "nt":
        launcher = _write_hook_launcher(_home() / ".claude" / "hooks", engine_root)
        return f'"{launcher}" {arg}'
    return f'PYTHONPATH="{engine_root}" python3 -m error_contract.hooks_runner {arg}'


def _without_error_contract(groups: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Hook groups with earlier Error Contract handlers removed; empty groups are dropped."""
    def ours(handler: dict[str, Any]) -> bool:
        command = str(handler.get("command", ""))
        return "error-contract-hook" in command or "error_contract.hooks_runner" in command

    kept = []
    for group in groups:
        handlers = [h for h in group.get("hooks") or [] if not ours(h)]
        if handlers:
            kept.append({**group, "hooks": handlers})
    return kept


def install_claude_hooks(engine_root: str) -> dict[str, str]:
    """Claude Code hooks in ~/.claude/settings.json: preflight, edit marks and the Stop gate.

    Merges into the user's settings: only earlier Error Contract handlers are replaced,
    every other key and hook stays as it is. A settings file that is not valid JSON is
    left untouched and reported.
    """
    settings = _home() / ".claude" / "settings.json"
    data: dict[str, Any] = {}
    if settings.is_file():
        try:
            data = json.loads(settings.read_text(encoding="utf-8-sig") or "{}")
        except json.JSONDecodeError:
            return {"settings": str(settings), "status": "skipped: settings.json is not valid JSON"}
    if not isinstance(data, dict):
        return {"settings": str(settings), "status": "skipped: settings.json is not an object"}
    hooks = data.setdefault("hooks", {})
    for event, matcher, arg, timeout in CLAUDE_HOOK_EVENTS:
        kept = _without_error_contract(hooks.get(event) or [])
        ours: dict[str, Any] = {"hooks": [{"type": "command", "timeout": timeout,
                                           "command": _claude_hook_command(engine_root, arg)}]}
        if matcher:
            ours = {"matcher": matcher, **ours}
        hooks[event] = kept + [ours]
    settings.parent.mkdir(parents=True, exist_ok=True)
    settings.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return {"settings": str(settings), "status": "merged"}


def install_codex_hooks(engine_root: str) -> dict[str, str]:
    """Codex-native hooks via ~/.codex/hooks.json (official discovery path).

    Codex 0.147+ (features.hooks stable=true):
      - SessionStart: stdout additionalContext -> developer context
      - PostToolUse matcher apply_patch|Edit|Write -> dirty files
      - Stop: {decision:block, reason} continues agent (no hookSpecificOutput!)

    Hooks must be trusted once via Codex `/hooks` UI before they run.
    """
    codex_home = _home() / ".codex"
    codex_home.mkdir(parents=True, exist_ok=True)
    scripts = codex_home / "hooks"
    scripts.mkdir(parents=True, exist_ok=True)
    launcher = _write_hook_launcher(scripts, engine_root, "error-contract-hook.cmd")

    template = PLUGIN_ROOT / "hooks" / "codex-hooks.json"
    if template.is_file():
        data = json.loads(template.read_text(encoding="utf-8-sig"))
    else:
        data = {"hooks": {}}

    # Absolute Windows-safe launcher commands (session cwd is project, not codex home)
    for event, groups in list((data.get("hooks") or {}).items()):
        for group in groups:
            for h in group.get("hooks") or []:
                if h.get("type") != "command":
                    continue
                arg = {
                    "SessionStart": "session_start",
                    "PostToolUse": "post_tool_use",
                    "Stop": "stop",
                }.get(event, "stop")
                # Codex: command can be string; commandWindows optional override
                cmd = f'"{launcher}" {arg}'
                h["command"] = cmd
                h["commandWindows"] = cmd
                h.pop("env", None)

    dst = codex_home / "hooks.json"
    # Merge carefully: if user already has hooks.json, only replace our EC block
    # by rewriting whole file if it's ours (description marker) or merging events.
    existing: dict[str, Any] = {}
    if dst.is_file():
        try:
            existing = json.loads(dst.read_text(encoding="utf-8-sig"))
        except json.JSONDecodeError:
            existing = {}
    # Always merge: other contracts (Crypto Contract) add their own handlers to this file.
    if existing.get("hooks"):
        # merge our events into existing
        final = existing
        final.setdefault("hooks", {})
        for ev, groups in (data.get("hooks") or {}).items():
            # drop previous EC handlers (command contains error-contract-hook)
            old = final["hooks"].get(ev) or []
            kept = []
            for g in old:
                hs = []
                for h in g.get("hooks") or []:
                    c = str(h.get("command") or h.get("commandWindows") or "")
                    if "error-contract" not in c.lower():
                        hs.append(h)
                if hs:
                    ng = dict(g)
                    ng["hooks"] = hs
                    kept.append(ng)
            final["hooks"][ev] = kept + groups
        status = "merged"
    else:
        final = data
        status = "wrote"

    final["description"] = (
        "Error Contract ambient: preflight on SessionStart, dirty on apply_patch, "
        "gate on Stop (Codex-native). Trust via /hooks once."
    )
    dst.write_text(json.dumps(final, indent=2) + "\n", encoding="utf-8")

    # Ensure features.hooks stays enabled (don't clobber whole config)
    cfg = codex_home / "config.toml"
    cfg_note = "unchanged"
    if cfg.is_file():
        text = cfg.read_text(encoding="utf-8-sig", errors="ignore")
        if re.search(r"(?m)^\s*hooks\s*=\s*false\b", text):
            cfg_note = "WARNING: features.hooks=false - set hooks=true"
        elif "[features]" in text and re.search(r"(?m)^\s*hooks\s*=\s*true\b", text):
            cfg_note = "hooks=true already"
        elif "[features]" in text:
            # append hooks = true under features if missing
            if not re.search(r"(?m)^\s*hooks\s*=", text):
                text2 = re.sub(
                    r"(?m)^(\[features\]\s*)$",
                    r"\1\nhooks = true  # error-contract ambient\n",
                    text,
                    count=1,
                )
                if text2 != text:
                    cfg.write_text(text2, encoding="utf-8")
                    cfg_note = "added hooks=true under [features]"
                else:
                    cfg_note = "features present; ensure hooks=true"
        else:
            cfg.write_text(
                text.rstrip()
                + "\n\n[features]\nhooks = true  # error-contract ambient\n",
                encoding="utf-8",
            )
            cfg_note = "appended [features] hooks=true"
    else:
        cfg.write_text(
            "# minimal config for Error Contract ambient hooks\n[features]\nhooks = true\n",
            encoding="utf-8",
        )
        cfg_note = "created config.toml with hooks=true"

    return {
        "hooks_json": str(dst),
        "launcher": str(launcher),
        "merge": status,
        "config": cfg_note,
        "trust_note": "Open Codex /hooks and trust Error Contract hooks once",
    }


def install_antigravity(engine_root: str, block: str, hooks: bool) -> dict[str, str]:
    """One global Antigravity plugin: skill, always-on rule (rules/AGENTS.md) and hooks.json.

    Antigravity hooks read camelCase JSON on stdin; hooks_runner detects that shape.
    """
    plugin = _antigravity_config() / "plugins" / "error-contract"
    if plugin.exists():
        shutil.rmtree(plugin)
    skill = plugin / "skills" / "error-contract"
    _copy_tree(SKILL_SRC, skill)
    (skill / "ENGINE_ROOT.txt").write_text(engine_root + "\n", encoding="utf-8")
    (plugin / "rules").mkdir(parents=True)
    (plugin / "rules" / "AGENTS.md").write_text(block, encoding="utf-8")
    (plugin / "plugin.json").write_text(
        json.dumps({"name": "error-contract", "author": "J. Apps"}, indent=2) + "\n", encoding="utf-8"
    )
    out = {"plugin": str(plugin)}
    if hooks:
        launcher = _write_hook_launcher(plugin / "hooks", engine_root)
        data = {
            "error-contract": {
                "SessionStart": [{"type": "command", "command": f'"{launcher}" session_start', "timeout": 30}],
                "PostToolUse": [{
                    "matcher": AGY_EDIT_MATCHER,
                    "hooks": [{"type": "command", "command": f'"{launcher}" post_tool_use', "timeout": 10}],
                }],
                "Stop": [{"type": "command", "command": f'"{launcher}" stop', "timeout": 120}],
            }
        }
        (plugin / "hooks.json").write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        out["hooks_json"] = str(plugin / "hooks.json")
    return out


ZCODE_HOOK_EVENTS = (
    # event, matcher, argument, timeout in seconds
    ("SessionStart", "", "session_start", 30),
    ("PostToolUse", "Write|Edit|ApplyPatch", "post_tool_use", 15),
    ("Stop", "", "stop", 120),
)


def _zcode_handler(engine_root: str, arg: str, timeout: int) -> dict[str, Any]:
    """Argument vector (type "process"): no shell, so no quoting differences on Windows."""
    if os.name == "nt":
        launcher = _write_hook_launcher(_home() / ".zcode" / "hooks", engine_root)
        command, args = "cmd", ["/d", "/c", str(launcher), arg]
    else:
        command, args = "env", [f"PYTHONPATH={engine_root}", "python3", "-m", "error_contract.hooks_runner", arg]
    return {"type": "process", "command": command, "args": args, "timeoutMs": timeout * 1000}


def install_zcode_hooks(engine_root: str) -> dict[str, str]:
    """ZCode hooks in ~/.zcode/cli/config.json (hooks.events, needs hooks.enabled).

    Only earlier Error Contract handlers are replaced; every other key and hook stays. An
    explicit hooks.enabled=false is the user's choice and is reported, not changed.
    """
    config = _home() / ".zcode" / "cli" / "config.json"
    data: Any = {}
    if config.is_file():
        try:
            data = json.loads(config.read_text(encoding="utf-8-sig") or "{}")
        except json.JSONDecodeError:
            return {"config": str(config), "status": "skipped: config.json is not valid JSON"}
    if not isinstance(data, dict) or not isinstance(data.setdefault("hooks", {}), dict):
        return {"config": str(config), "status": "skipped: config.json has no hooks object"}
    hooks, status = data["hooks"], "merged"
    if hooks.setdefault("enabled", True) is not True:
        status = "merged, but hooks.enabled is false: ZCode does not run them"
    events = hooks.setdefault("events", {})
    if not isinstance(events, dict):
        return {"config": str(config), "status": "skipped: hooks.events is not an object"}

    def ours(handler: dict[str, Any]) -> bool:
        text = f"{handler.get('command', '')} {handler.get('args', '')}"
        return "error-contract-hook" in text or "error_contract.hooks_runner" in text

    for event, matcher, arg, timeout in ZCODE_HOOK_EVENTS:
        kept = []
        for group in events.get(event) or []:
            handlers = [h for h in group.get("hooks") or [] if not ours(h)]
            if handlers:
                kept.append({**group, "hooks": handlers})
        entry: dict[str, Any] = {"hooks": [_zcode_handler(engine_root, arg, timeout)]}
        if matcher:
            entry = {"matcher": matcher, **entry}
        events[event] = kept + [entry]
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return {"config": str(config), "status": status}


def install_skills(
    *,
    engines: list[str] | None = None,
    write_global_agents: bool = True,
    engine_root: str | Path | None = None,
    always_active: bool = True,
    install_hooks: bool = True,
    install_rules: bool = True,
) -> dict[str, Any]:
    """Copy skill-pack + always-active rules + Grok hooks for ambient enforcement."""
    if not SKILL_SRC.is_dir():
        raise FileNotFoundError(f"Skill pack missing: {SKILL_SRC}")

    engine_root = str(Path(engine_root or PLUGIN_ROOT).resolve())
    wanted = set(engines or ["grok", "codex", "claude"])
    unknown = sorted(wanted - set(ENGINES))
    if unknown:
        raise ValueError(f"Unknown engines: {', '.join(unknown)} (choose from {', '.join(ENGINES)})")
    results: dict[str, Any] = {
        "engine_root": engine_root,
        "skills": {},
        "globals": {},
        "always_active": always_active,
        "skipped": sorted(name for name in wanted if _engine_missing(name)),
    }
    wanted -= set(results["skipped"])

    targets = target_dirs()
    for name, dst in targets.items():
        if name not in wanted:
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        files = _copy_tree(SKILL_SRC, dst)
        path_file = dst / "ENGINE_ROOT.txt"
        path_file.write_text(engine_root + "\n", encoding="utf-8")
        results["skills"][name] = {"dir": str(dst), "files": len(files) + 1}

    if write_global_agents and always_active:
        block = always_active_block(engine_root)
        globals_map = {
            "grok": _home() / ".grok" / "AGENTS.md",
            "codex": _home() / ".codex" / "AGENTS.md",
            "claude": _home() / ".claude" / "CLAUDE.md",
            "zcode": _home() / ".zcode" / "AGENTS.md",
        }
        for name, gpath in globals_map.items():
            if name not in wanted:
                continue
            status = upsert_marked_section(gpath, block)
            results["globals"][name] = {"path": str(gpath), "status": status}

        always_copy = _home() / ".error_contract" / "ALWAYS_ACTIVE.md"
        always_copy.parent.mkdir(parents=True, exist_ok=True)
        always_copy.write_text(block, encoding="utf-8")
        results["always_active_file"] = str(always_copy)

    if "antigravity" in wanted:
        results["antigravity"] = install_antigravity(
            engine_root, always_active_block(engine_root), hooks=install_hooks
        )
    if install_rules and ("grok" in wanted or "claude" in wanted):
        results["rules"] = install_grok_rules(engine_root)
    if install_hooks:
        results["hooks"] = {}
        if "grok" in wanted:
            results["hooks"]["grok"] = install_grok_hooks(engine_root)
        if "codex" in wanted:
            results["hooks"]["codex"] = install_codex_hooks(engine_root)
        if "claude" in wanted:
            results["hooks"]["claude"] = install_claude_hooks(engine_root)
        if "zcode" in wanted:
            results["hooks"]["zcode"] = install_zcode_hooks(engine_root)

    hint = _home() / ".error_contract" / "ENGINE_ROOT.txt"
    hint.parent.mkdir(parents=True, exist_ok=True)
    hint.write_text(engine_root + "\n", encoding="utf-8")
    results["hint_file"] = str(hint)
    return results


def format_install(result: dict[str, Any]) -> str:
    lines = [
        "=== error-contract ambient install ===",
        f"Engine : {result.get('engine_root')}",
        f"Hint   : {result.get('hint_file')}",
        f"Always : {result.get('always_active')}  ({result.get('always_active_file', '-')})",
        "",
        "Skills (optional deep-dive / slash):",
    ]
    for k, v in (result.get("skills") or {}).items():
        lines.append(f"  {k}: {v.get('dir')} ({v.get('files')} files)")
    lines.append("")
    lines.append("ALWAYS ACTIVE globals:")
    for k, v in (result.get("globals") or {}).items():
        lines.append(f"  {k}: [{v.get('status')}] {v.get('path')}")
    if result.get("rules"):
        lines.append("")
        lines.append("Grok/Claude rules (auto-injected every session):")
        for k, v in result["rules"].items():
            lines.append(f"  {k}: {v}")
    if result.get("hooks"):
        lines.append("")
        lines.append("Lifecycle hooks:")
        for eng, meta in result["hooks"].items():
            lines.append(f"  [{eng}]")
            if isinstance(meta, dict):
                for k, v in meta.items():
                    lines.append(f"    {k}: {v}")
            else:
                lines.append(f"    {meta}")
        lines.extend([
            "  Grok: /hooks -> reload (r) or new session",
            "  Codex: /hooks -> review & trust Error Contract hooks once",
            "  Claude Code: new session (hooks live in ~/.claude/settings.json)",
            "  ZCode: new session (hooks live in ~/.zcode/cli/config.json)",
        ])
    if result.get("antigravity"):
        lines.append("")
        lines.append("Antigravity plugin (skill + always-on rule + hooks):")
        for k, v in result["antigravity"].items():
            lines.append(f"  {k}: {v}")
    if result.get("skipped"):
        lines.append("")
        lines.append("Skipped (app not installed): " + ", ".join(result["skipped"]))
    lines.append("")
    lines.append("Ambient CLI: error-contract preflight . | gate . | slap .")
    return "\n".join(lines) + "\n"
