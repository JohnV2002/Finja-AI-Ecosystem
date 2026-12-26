"""
======================================================================
                         Error Contract
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  error_contract/hooks_runner.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 1.8.0
  Description:
    Dual-harness hooks for Grok (camelCase) and Codex (snake_case).

  New in v1.8.0:
    • The Stop gate checks every project the session edited, wherever it sits
    • Edits of NotebookEdit and Antigravity count; MCP tools without a file path do not

  New in v1.6.0:
    • Stop gate blocks once when it crashes instead of passing
    • Loop guard resets on every new edit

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
import sys
from pathlib import Path
from typing import Any

from .ambient import (
    EDIT_TOOLS,
    clear_edits,
    edited_projects,
    gate,
    is_code_project,
    load_session_state,
    mark_edit,
    preflight,
    save_session_state,
)

# Codex apply_patch path markers
_PATCH_FILE_RE = re.compile(
    r"^\*\*\* (?:Update|Add|Delete|Rename) File: (.+)$",
    re.MULTILINE,
)


def _read_stdin() -> dict[str, Any]:
    raw = sys.stdin.read()
    if not raw.strip():
        return {}
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return {}


# Tools that always write a file of the workspace: without a path, the whole project counts as
# edited. Any other name that merely sounds like an edit (MCP tools) needs a path to count.
FILE_TOOLS = EDIT_TOOLS | {
    "ApplyPatch",
    "NotebookEdit",
    "write_to_file",
    "replace_file_content",
    "multi_replace_file_content",
    "code_action",
}
SHELL_TOOLS = {"Bash", "run_terminal_command"}  # an edit only when the command carries a patch

_EMITTED = False


def _emit(obj: dict[str, Any]) -> None:
    global _EMITTED
    _EMITTED = True
    sys.stdout.write(json.dumps(obj, ensure_ascii=False))


def _g(event: dict[str, Any], *keys: str, default: Any = None) -> Any:
    """Read first present key (camelCase or snake_case)."""
    for k in keys:
        if k in event and event[k] is not None:
            return event[k]
    return default


def _is_antigravity(event: dict[str, Any]) -> bool:
    """Antigravity payloads are camelCase with conversationId and toolCall / terminationReason."""
    return "conversationId" in event


def _workspace_given(event: dict[str, Any]) -> Path:
    """The workspace as the harness spells it; edited paths usually share this spelling."""
    paths = event.get("workspacePaths")
    if not event.get("cwd") and isinstance(paths, list) and paths:
        return Path(str(paths[0]))
    for key in (
        "cwd",
        "workspaceRoot",
        "workspace_root",
        "CLAUDE_PROJECT_DIR",
    ):
        v = event.get(key)
        if v:
            return Path(str(v))
    wr = (
        os.environ.get("GROK_WORKSPACE_ROOT")
        or os.environ.get("CLAUDE_PROJECT_DIR")
        or os.environ.get("CODEX_CWD")
    )
    return Path(wr) if wr else Path.cwd()


def _workspace(event: dict[str, Any]) -> Path:
    given = _workspace_given(event)
    try:
        return given.resolve()
    except OSError:
        return given


def _session_id(event: dict[str, Any]) -> str:
    return str(_g(event, "session_id", "sessionId", "conversationId", default="") or "")


def _is_codex(event: dict[str, Any]) -> bool:
    """Heuristic: Codex uses snake_case hook_event_name + session_id."""
    if "hook_event_name" in event or "session_id" in event:
        return True
    if os.environ.get("CODEX_HOME") and not os.environ.get("GROK_HOOK_EVENT"):
        # weak signal - prefer payload shape
        pass
    return False


def _tool_call(event: dict[str, Any]) -> dict[str, Any]:
    call = event.get("toolCall")
    return call if isinstance(call, dict) else {}


def _tool_name(event: dict[str, Any]) -> str:
    return str(_g(event, "tool_name", "toolName", default="") or _tool_call(event).get("name") or "")


def _tool_input(event: dict[str, Any]) -> dict[str, Any]:
    tin = _g(event, "tool_input", "toolInput", default=None)
    if tin is None:
        tin = _tool_call(event).get("args")
    return tin if isinstance(tin, dict) else {}


def _paths_from_tool(tool: str, tin: dict[str, Any]) -> list[str]:
    paths: list[str] = []
    for k in (
        "path",
        "file_path",
        "target_file",
        "filePath",
        "file",
        "targetFile",
        "TargetFile",
        "AbsolutePath",
        "FilePath",
        "notebook_path",
    ):
        v = tin.get(k)
        if v:
            paths.append(str(v).replace("\\", "/"))
    # Codex apply_patch: tool_input.command holds the patch body
    cmd = tin.get("command") or tin.get("patch_text")  # patch_text: ZCode ApplyPatch
    if isinstance(cmd, str) and (
        tool in {"apply_patch", "Edit", "Write", "Bash"} or "***" in cmd
    ):
        for m in _PATCH_FILE_RE.finditer(cmd):
            paths.append(m.group(1).strip().replace("\\", "/"))
        # also simple "path" lines in unified patches
        for m in re.finditer(r"(?m)^\+\+\+ [ab]/(.+)$", cmd):
            p = m.group(1).strip()
            if p != "/dev/null":
                paths.append(p.replace("\\", "/"))
    # dedupe
    out: list[str] = []
    for p in paths:
        if p and p not in out:
            out.append(p)
    return out


def _is_edit_tool(tool: str) -> bool:
    if not tool:
        return False
    if tool in EDIT_TOOLS:
        return True
    if tool in {"apply_patch", "Edit", "Write", "MultiEdit", "Bash"}:
        # Bash only if we extracted patch paths later
        return tool != "Bash"
    # MCP write-ish
    low = tool.lower()
    if "write" in low or "edit" in low or "patch" in low or "replace" in low or "code_action" in low:
        return True
    return False


def handle_session_start(event: dict[str, Any]) -> int:
    root = _workspace(event)
    sid = _session_id(event)
    if not is_code_project(root):
        return 0
    try:
        result = preflight(root, session_id=sid)
    except Exception:
        return 0

    # Build brief for model context
    brief = ""
    try:
        state = load_session_state(sid)
        p = state.get("preflight") or {}
        if p:
            brief = (
                f"[Error Contract preflight]\n"
                f"status={p.get('status')} prefix={p.get('prefix')}\n"
                f"exceptions={p.get('exceptions_path') or '-'}\n"
                f"active={p.get('active_md')}\n"
                f"Use structured PREFIX-xxx errors; no print/console as error path.\n"
                f"If needs_onboard: ask human before inventing a prefix.\n"
                f"After edits, Stop gate runs error-contract gate (new findings only)."
            )
        elif result.get("brief"):
            brief = result["brief"][:2000]
    except Exception:
        brief = ""

    if not brief:
        return 0

    if _is_antigravity(event):
        _emit({"injectSteps": [{"systemMessage": {"systemMessage": brief}}]})
        return 0
    # Codex: JSON additionalContext OR plain text both inject as developer context.
    # Prefer JSON for structure. Grok may ignore SessionStart stdout - file still written.
    _emit(
        {
            "hookSpecificOutput": {
                "hookEventName": "SessionStart",
                "additionalContext": brief,
            }
        }
    )
    return 0


def handle_post_tool_use(event: dict[str, Any]) -> int:
    tool = _tool_name(event)
    tin = _tool_input(event)
    paths = _paths_from_tool(tool, tin)
    response = _g(event, "tool_response", default=None)  # ZCode ApplyPatch lists the files it wrote
    changed = response.get("files") if isinstance(response, dict) else None
    for item in changed or []:
        written = str(item.get("filePath") or "").replace("\\", "/") if isinstance(item, dict) else ""
        if written and written not in paths:
            paths.append(written)

    if not _is_edit_tool(tool) and not (paths and tool in SHELL_TOOLS):
        return 0
    if not paths and tool not in FILE_TOOLS:
        return 0

    sid = _session_id(event)
    root = str(_workspace(event))
    try:
        for p in paths or [""]:
            mark_edit(path=p, tool_name="apply_patch", session_id=sid, workspace_root=root)
    except Exception as exc:  # noqa: BLE001
        # Losing the edit mark would let the Stop gate skip this file: say so on stderr.
        sys.stderr.write(f"error-contract: could not record the edit ({type(exc).__name__})\n")
    return 0


def _could_not_run(exc: Exception, where: str = "") -> str:
    return (f"Error Contract gate could not run{where} ({type(exc).__name__}). "
            "Run `error-contract gate . --force` there and fix the cause before finishing.")


def _gate_edits(workspace: Path, state: dict[str, Any], sid: str, stop_active: bool) -> list[str]:
    """Gate each project this session edited and settle the clean ones; one message per failing project.

    A broken gate must not wave the turn through: it blocks once, then lets the agent go
    (``stop_active``), and the edits stay open.
    """
    try:
        projects = edited_projects(workspace, state)
    except Exception as exc:  # noqa: BLE001
        return [] if stop_active else [_could_not_run(exc)]
    messages: list[str] = []
    still_open: set[str] = set()
    for project in projects:
        files = [] if project.whole else list(project.files.values())
        try:
            result = gate(project.root, session_id=sid, only_edited=True, files=files)
        except Exception as exc:  # noqa: BLE001
            still_open.update(project.files, project.whole)
            if not stop_active:
                messages.append(_could_not_run(exc, f" in {project.root.name}"))
            continue
        if not (result.get("skipped") or result.get("ok")):
            still_open.update(project.files, project.whole)
            messages.append(result.get("summary")
                            or "Error Contract: new violations vs baseline. Fix before finishing.")
    clear_edits(sid, set(state.get("edited_files") or []) - still_open,
                set(state.get("whole_projects") or []) - still_open)
    return messages


def handle_stop(event: dict[str, Any]) -> int:
    # Grok: reason == end_turn; Codex Stop fires at turn end (matcher ignored).
    # Codex session-end is SessionEnd, not Stop - so Stop here is turn gate.
    reason = str(_g(event, "reason", default="") or "")
    # Grok session-end fires Stop with channel_closed/shutdown - skip those
    if reason in {"channel_closed", "shutdown", "other"}:
        return 0
    antigravity = _is_antigravity(event)
    if antigravity and _g(event, "terminationReason", default="NO_TOOL_CALL") != "NO_TOOL_CALL":
        return 0  # cancelled, error or budget: never hold those back

    sid = _session_id(event)
    state = load_session_state(sid)
    # Loop guard: three blocks in a row without a new edit (mark_edit resets the count).
    if state.get("gate_blocks", 0) >= 3:
        return 0
    stop_active = bool(_g(event, "stop_hook_active", "stopHookActive", "continuationActive", default=False))
    if stop_active and state.get("gate_blocks", 0) >= 2:
        return 0

    if not state.get("dirty"):
        return 0

    # No preflight here: it would seed a missing baseline with the very edits to be checked.
    messages = _gate_edits(_workspace_given(event), state, sid, stop_active)
    if not messages:
        return 0

    state = load_session_state(sid)
    state["gate_blocks"] = int(state.get("gate_blocks") or 0) + 1
    save_session_state(state, sid)

    reason_text = "\n\n".join(messages)
    if antigravity:
        _emit({"decision": "continue", "reason": reason_text})
        return 0
    # Codex + Grok both accept this shape. Do NOT add hookSpecificOutput on Stop (Codex rejects).
    _emit({"decision": "block", "reason": reason_text})
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = list(argv or sys.argv[1:])
    event = _read_stdin()
    name = ""
    if argv:
        name = argv[0].strip().lower().replace("-", "_")
    if not name:
        name = str(
            _g(event, "hook_event_name", "hookEventName", default="") or ""
        ).lower()
    name = name.replace("pretooluse", "pre_tool_use")
    mapping = {
        "sessionstart": "session_start",
        "session_start": "session_start",
        "posttooluse": "post_tool_use",
        "post_tool_use": "post_tool_use",
        "stop": "stop",
        "subagentstop": "stop",
        "subagent_stop": "stop",
    }
    name = mapping.get(name, name)

    handlers = {"session_start": handle_session_start, "post_tool_use": handle_post_tool_use,
                "stop": handle_stop}
    code = handlers[name](event) if name in handlers else 0
    if _is_antigravity(event) and not _EMITTED:
        _emit({})  # Antigravity parses stdout strictly: always answer with a JSON object
    return code


if __name__ == "__main__":
    raise SystemExit(main())
