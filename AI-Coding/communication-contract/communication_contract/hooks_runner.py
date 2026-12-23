"""
======================================================================
                        Communication Contract
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  communication_contract / hooks_runner.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 0.8.0
  Description: Agent hooks: remember edited files, run the communication gate on them at turn end.

  New in v0.8.0:
    - Reads ZCode ApplyPatch payloads (patch_text, tool_response.files)

  New in v0.7.0:
    - First version: PostToolUse marks edited files, Stop blocks on critical/high findings
      in those files, contract problems and vendored jcomm drift (Claude Code, Codex, Grok)

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License.

======================================================================
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

from .contract import CONTRACT_FILE, load_contract, validate_contract
from .detect import detect_project
from .models import BLOCKING
from .scanner import scan_project

MAX_BLOCKS = 3  # loop guard: after three blocks without a new edit the agent may stop
MAX_LISTED = 12
_PATCH_FILE = re.compile(r"^\*\*\* (?:Add|Update) File: (.+)$", re.MULTILINE)
_PATH_KEYS = ("file_path", "path", "filePath", "target_file", "targetFile", "notebook_path", "AbsolutePath")


def _state_dir() -> Path:
    return Path(os.environ.get("COMMUNICATION_CONTRACT_HOME") or Path.home() / ".communication_contract") / "sessions"


def _state_file(session: str) -> Path:
    name = hashlib.sha256((session or "default").encode("utf-8")).hexdigest()[:24]
    return _state_dir() / f"{name}.json"


def load_state(session: str) -> dict[str, Any]:
    try:
        data = json.loads(_state_file(session).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"files": [], "blocks": 0}
    return data if isinstance(data, dict) else {"files": [], "blocks": 0}


def save_state(session: str, state: dict[str, Any]) -> None:
    path = _state_file(session)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state), encoding="utf-8")


def _workspace(event: dict[str, Any]) -> Path:
    for value in (event.get("cwd"), event.get("workspaceRoot"), os.environ.get("CLAUDE_PROJECT_DIR"),
                  os.environ.get("GROK_WORKSPACE_ROOT")):
        if value:
            return Path(str(value)).expanduser().resolve()
    paths = event.get("workspacePaths")
    if isinstance(paths, list) and paths:
        return Path(str(paths[0])).resolve()
    return Path.cwd().resolve()


def _session(event: dict[str, Any]) -> str:
    return str(event.get("session_id") or event.get("sessionId") or event.get("conversationId") or "")


def edited_paths(event: dict[str, Any]) -> list[str]:
    """File paths an edit tool wrote, from Claude Code, Codex (apply_patch) or Grok payloads."""
    tool_input = event.get("tool_input") or event.get("toolInput") or (event.get("toolCall") or {}).get("args") or {}
    if not isinstance(tool_input, dict):
        return []
    paths = [str(tool_input[key]) for key in _PATH_KEYS if tool_input.get(key)]
    command = tool_input.get("command") or tool_input.get("input") or tool_input.get("patch_text")
    if isinstance(command, str):
        paths.extend(match.strip() for match in _PATCH_FILE.findall(command))
    response = event.get("tool_response")  # ZCode ApplyPatch lists the files it wrote
    changed = response.get("files") if isinstance(response, dict) else None
    paths.extend(str(item["filePath"]) for item in changed or [] if isinstance(item, dict) and item.get("filePath"))
    return list(dict.fromkeys(paths))


def _relative(root: Path, raw: str) -> str | None:
    candidate = Path(raw)
    candidate = (candidate if candidate.is_absolute() else root / candidate).resolve()
    try:
        return candidate.relative_to(root).as_posix()
    except ValueError:
        return None


def handle_post_tool_use(event: dict[str, Any]) -> dict[str, Any] | None:
    paths = edited_paths(event)
    if not paths:
        return None
    root = _workspace(event)
    session = _session(event)
    state = load_state(session)
    if state.get("root") != str(root):
        state = {"root": str(root), "files": [], "blocks": 0}
    for raw in paths:
        rel = _relative(root, raw)
        if rel and rel not in state["files"]:
            state["files"].append(rel)
    state["blocks"] = 0  # a new edit earns a new check
    save_state(session, state)
    return None


def handle_stop(event: dict[str, Any]) -> dict[str, Any] | None:
    if str(event.get("reason") or "") in {"channel_closed", "shutdown"}:
        return None
    session = _session(event)
    state = load_state(session)
    files = state.get("files") or []
    root = Path(state.get("root") or _workspace(event))
    if not files or int(state.get("blocks") or 0) >= MAX_BLOCKS:
        return None
    if detect_project(root).exempt:
        return None
    contract = load_contract(root)
    findings = scan_project(root, contract=contract, only=files)
    blocking = [item for item in findings if item.severity in BLOCKING]
    problems = validate_contract(root) if (root / CONTRACT_FILE).is_file() else []
    if not blocking and not problems:
        save_state(session, {"root": str(root), "files": [], "blocks": 0})
        return None
    state["blocks"] = int(state.get("blocks") or 0) + 1
    save_state(session, state)
    lines = [(f"Communication Contract gate: {len(blocking)} critical/high finding(s), {len(problems)} contract "
             "problem(s) after this turn's edits. Fix them, or add 'communication-contract: allow <RULE> <reason>' "
             "only for a real false positive.")]
    lines.extend(f"- contract: {problem}" for problem in problems[:MAX_LISTED])
    for item in blocking[:MAX_LISTED]:
        lines.append(f"- {item.rule} {item.path}:{item.line} {item.title}. {item.fix}")
    if len(blocking) > MAX_LISTED:
        lines.append(f"- ... {len(blocking) - MAX_LISTED} more (communication-contract gate .)")
    return {"decision": "block", "reason": "\n".join(lines)}


HANDLERS = {"post_tool_use": handle_post_tool_use, "stop": handle_stop}


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    raw = sys.stdin.read()
    try:
        event = json.loads(raw) if raw.strip() else {}
    except ValueError:
        event = {}
    if not isinstance(event, dict):
        event = {}
    name = (args[0] if args else str(event.get("hook_event_name") or "")).lower().replace("-", "_")
    name = {"posttooluse": "post_tool_use", "subagentstop": "stop"}.get(name, name)
    handler = HANDLERS.get(name)
    if handler is None:
        return 0
    try:
        answer = handler(event)
    except (OSError, ValueError) as exc:
        # The hook must never break the agent; say why it did not check.
        sys.stderr.write(f"communication-contract hook: skipped ({type(exc).__name__})\n")
        return 0
    if answer:
        sys.stdout.write(json.dumps(answer, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
