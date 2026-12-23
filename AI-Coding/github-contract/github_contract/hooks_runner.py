"""
======================================================================
                         GitHub Contract
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  github-contract / hooks_runner
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 1.5.0
  Description: SessionStart preflight context + Stop gate for GitHub Contract.

  New in v1.5.0:
    - Claude Code: PostToolUse remembers edited files, stop_edited gates only
      those, each in its own module, also outside the session folder
    - Payloads are read as UTF-8 and answered in ASCII JSON on every console

  New in v1.4.0:
    - Stop gate checks only changed files and blocks on every critical or
      high finding; a scanner failure blocks once instead of passing
    - Session brief names the gate command

  New in v1.1.0:
    - Aligned hook context with the cross-project plugin identity

  New in v1.0.1:
    - Module version alignment; hook behavior is unchanged

  New in v1.0.0:
    - Dual harness snake_case (Codex) / camelCase (Grok)

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License.

======================================================================
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Any

from .detect import detect_module
from .scanner import changed_files, scan_module

MAX_BLOCKS = 3  # loop guard: after three blocks without a new edit the agent may stop
MAX_LISTED = 15
MODULE_MARKERS = ("github_contract.json", "pyproject.toml", "package.json")


def _read() -> dict[str, Any]:
    # Agents send UTF-8; the Windows console code page would garble paths with umlauts.
    buffer = getattr(sys.stdin, "buffer", None)
    raw = buffer.read().decode("utf-8", errors="replace") if buffer else sys.stdin.read()
    if not raw.strip():
        return {}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _g(ev: dict[str, Any], *keys: str, default: Any = None) -> Any:
    for k in keys:
        if k in ev and ev[k] is not None:
            return ev[k]
    return default


def _is_antigravity(ev: dict[str, Any]) -> bool:
    """Antigravity payloads are camelCase with conversationId."""
    return "conversationId" in ev


def _emit(ev: dict[str, Any], obj: dict[str, Any]) -> None:
    global _EMITTED
    _EMITTED = True
    sys.stdout.write(json.dumps(obj))


_EMITTED = False


def _cwd(ev: dict[str, Any]) -> Path:
    paths = ev.get("workspacePaths")
    if not ev.get("cwd") and isinstance(paths, list) and paths:
        return Path(str(paths[0])).resolve()
    for k in ("cwd", "workspaceRoot", "workspace_root"):
        v = ev.get(k)
        if v:
            return Path(str(v)).resolve()
    return Path.cwd().resolve()


def handle_session_start(ev: dict[str, Any]) -> int:
    root = _cwd(ev)
    try:
        prof = detect_module(root)
    except Exception:
        return 0
    if not (prof.is_git or prof.is_githubish or "readme" in prof.signals):
        return 0
    brief = (
        f"[GitHub Contract preflight]\n"
        f"root={prof.root}\n"
        f"module={prof.module_name} version={prof.declared_version or '(unset)'}\n"
        f"git={prof.is_git} githubish={prof.is_githubish} signals={','.join(prof.signals)}\n"
        f"RULES: ecosystem headers on all source files; ONE module version "
        f"MAJOR.FEATURES.BUGS in every file (changelog may differ); "
        f"no secrets/private paths; README License+Support+version.\n"
        f"Run: github-contract gate . (changed files) / scan . --version {prof.declared_version or 'X.Y.Z'}"
    )
    # write active note
    try:
        d = root / ".github_contract"
        d.mkdir(exist_ok=True)
        (d / "ACTIVE.md").write_text("# GitHub Contract\n\n```\n" + brief + "\n```\n", encoding="utf-8")
    except OSError:
        pass
    if _is_antigravity(ev):
        _emit(ev, {"injectSteps": [{"systemMessage": {"systemMessage": brief}}]})
        return 0
    _emit(ev, {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": brief}})
    return 0


def handle_stop(ev: dict[str, Any]) -> int:
    reason = str(_g(ev, "reason", default="") or "")
    if reason in {"channel_closed", "shutdown", "other"}:
        return 0
    if _is_antigravity(ev) and (
        _g(ev, "terminationReason", default="NO_TOOL_CALL") != "NO_TOOL_CALL" or ev.get("continuationActive")
    ):
        return 0  # never hold back a cancelled turn, and ask at most once per turn
    repeated = bool(_g(ev, "stop_hook_active", "stopHookActive", default=False))
    decision = "continue" if _is_antigravity(ev) else "block"
    root = _cwd(ev)
    try:
        prof = detect_module(root)
        if not (prof.is_git or prof.is_githubish):
            return 0
        changed = changed_files(root)
        if changed == []:
            return 0  # nothing edited since HEAD: old debt is not this turn's job
        prof, findings = scan_module(root, profile=prof, only=changed)
    # A broken gate must be reported, never pass silently: catch everything the scan can raise.
    except Exception as exc:  # noqa: BLE001
        if repeated:
            return 0  # already reported once this turn; do not trap the agent in a loop
        _emit(ev, {"decision": decision, "reason": (
            f"GitHub Contract gate could not run ({type(exc).__name__}). "
            "Run `github-contract gate .` yourself and report the result before finishing.")})
        return 0
    bad = [f for f in findings if f.severity in {"critical", "high"}]
    if not bad:
        return 0
    lines = [
        f"GitHub Contract gate: {len(bad)} high/critical issue(s) in changed files of {prof.module_name}.",
        f"Module version target: {prof.declared_version or '(unset)'} (MAJOR.FEATURES.BUGS — same in EVERY file).",
        "",
    ]
    for f in bad[:15]:
        loc = f"{f.path}:{f.line}" if f.line else f.path
        lines.append(f"- [{f.severity}] {f.rule} @ {loc}: {f.message}")
    lines.append("")
    lines.append("Fix before finishing (false positive: allow it inline or in github_contract.json, with a reason). "
                 "CLI: github-contract gate .")
    _emit(ev, {"decision": decision, "reason": "\n".join(lines)})
    return 0


def _state_file(ev: dict[str, Any]) -> Path:
    session = str(_g(ev, "session_id", "sessionId", default="") or "default")
    base = Path(os.environ.get("GITHUB_CONTRACT_HOME") or Path.home() / ".github_contract")
    return base / "sessions" / f"{hashlib.sha256(session.encode('utf-8')).hexdigest()[:24]}.json"


def _load_state(ev: dict[str, Any]) -> dict[str, Any]:
    try:
        data = json.loads(_state_file(ev).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = None
    if not isinstance(data, dict):
        data = {}
    return {"files": list(data.get("files") or []), "blocks": int(data.get("blocks") or 0)}


def _save_state(ev: dict[str, Any], files: list[str], blocks: int) -> None:
    path = _state_file(ev)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"files": files, "blocks": blocks}), encoding="utf-8")


def handle_post_tool_use(ev: dict[str, Any]) -> int:
    """Claude Code: remember the file an edit tool wrote, wherever it lives."""
    tool_input = ev.get("tool_input")
    raw = _g(tool_input, "file_path", "notebook_path") if isinstance(tool_input, dict) else None
    if not raw:
        return 0
    try:
        path = str((_cwd(ev) / str(raw)).resolve())
        files = _load_state(ev)["files"]
        _save_state(ev, files if path in files else [*files, path], 0)  # a new edit earns a new check
    except OSError as exc:
        # Losing the mark would let the Stop gate skip this file: say so on stderr.
        sys.stderr.write(f"github-contract: could not record the edit ({type(exc).__name__})\n")
    return 0


def _module_root(path: Path) -> Path | None:
    """Module an edited file belongs to: nearest manifest, else nearest README, else the repository."""
    parents = list(path.parents)
    top = next((i for i, folder in enumerate(parents) if (folder / ".git").exists()), None)
    if top is None:
        return None  # not in git: nothing can be published from here
    inside = parents[: top + 1]
    for names in (MODULE_MARKERS, ("README.md",)):
        for folder in inside:
            if any((folder / name).is_file() for name in names):
                return folder
    return parents[top]


def _edited_findings(files: list[str]) -> list[str]:
    """One line per critical/high finding in the edited files, module by module."""
    modules: dict[Path, set[str]] = {}
    for raw in files:
        path = Path(raw)
        root = _module_root(path)
        if root is not None and path.is_file():
            modules.setdefault(root, set()).add(path.relative_to(root).as_posix())
    lines: list[str] = []
    for root, edited in modules.items():
        changed = changed_files(root)
        only = sorted(edited if changed is None else edited & set(changed))
        if not only:
            continue  # reverted, committed or ignored by git
        prof, findings = scan_module(root, only=only)
        for f in findings:
            if f.severity in {"critical", "high"}:
                loc = f"{f.path}:{f.line}" if f.line else f.path
                lines.append(f"- [{f.severity}] {prof.module_name} {prof.declared_version or '(no version)'}: "
                             f"{f.rule} @ {loc}: {f.message}")
    return lines


def handle_stop_edited(ev: dict[str, Any]) -> int:
    """Claude Code Stop gate: only files this session edited, never the user's own open changes."""
    state = _load_state(ev)
    files, blocks = state["files"], state["blocks"]
    if not files or blocks >= MAX_BLOCKS:
        return 0
    try:
        lines = _edited_findings(files)
    # A broken gate must be reported, never pass silently: catch everything the scan can raise.
    except Exception as exc:  # noqa: BLE001
        if _g(ev, "stop_hook_active", default=False):
            return 0  # already reported once this turn; do not trap the agent in a loop
        _emit(ev, {"decision": "block", "reason": (
            f"GitHub Contract gate could not run ({type(exc).__name__}). "
            "Run `github-contract gate .` in the edited module and report the result before finishing.")})
        return 0
    _save_state(ev, files if lines else [], blocks + 1 if lines else 0)
    if not lines:
        return 0
    text = [f"GitHub Contract gate: {len(lines)} critical/high issue(s) in files edited this session.", *lines[:MAX_LISTED]]
    if len(lines) > MAX_LISTED:
        text.append(f"- ... {len(lines) - MAX_LISTED} more (github-contract gate . in that module)")
    text.append("Fix before finishing (false positive: allow it inline or in github_contract.json, with a reason).")
    _emit(ev, {"decision": "block", "reason": "\n".join(text)})
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = list(argv or sys.argv[1:])
    ev = _read()
    name = (argv[0] if argv else str(_g(ev, "hook_event_name", "hookEventName", default=""))).lower()
    name = name.replace("-", "_")
    code = 0
    if name in {"session_start", "sessionstart"}:
        code = handle_session_start(ev)
    elif name in {"post_tool_use", "posttooluse"}:
        code = handle_post_tool_use(ev)
    elif name == "stop_edited":
        code = handle_stop_edited(ev)
    elif name in {"stop", "subagent_stop", "subagentstop"}:
        code = handle_stop(ev)
    if _is_antigravity(ev) and not _EMITTED:
        _emit(ev, {})  # Antigravity parses stdout strictly: always answer with a JSON object
    return code


if __name__ == "__main__":
    raise SystemExit(main())
