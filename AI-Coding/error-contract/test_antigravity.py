"""
======================================================================
                         Error Contract
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  test_antigravity.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 1.7.0
  Description:
    Kimi and Antigravity installs, Antigravity hook payloads.

  New in v1.5.0:
    • First version

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License.

======================================================================
"""

from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from error_contract import hooks_runner
from error_contract import install_skills as inst


class Install(unittest.TestCase):
    def test_antigravity_plugin_and_kimi_skill(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / ".gemini").mkdir()
            appdata = home / "AppData" / "Roaming"
            (appdata / "kimi-desktop" / "daimon-share" / "daimon").mkdir(parents=True)
            with patch.object(inst, "_home", lambda: home), patch.dict(os.environ, {"APPDATA": str(appdata)}):
                result = inst.install_skills(engines=["kimi", "antigravity"], install_rules=False)
            plugin = home / ".gemini" / "config" / "plugins" / "error-contract"
            self.assertTrue((plugin / "skills" / "error-contract" / "SKILL.md").is_file())
            self.assertIn("Error Contract", (plugin / "rules" / "AGENTS.md").read_text(encoding="utf-8"))
            hooks = json.loads((plugin / "hooks.json").read_text(encoding="utf-8"))["error-contract"]
            self.assertEqual({"SessionStart", "PostToolUse", "Stop"}, set(hooks))
            self.assertTrue((appdata / "kimi-desktop/daimon-share/daimon/skills/error-contract/SKILL.md").is_file())
            self.assertEqual([], result["skipped"])

    def test_missing_apps_are_skipped(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            with patch.object(inst, "_home", lambda: home), patch.dict(os.environ, {"APPDATA": str(home / "none")}):
                result = inst.install_skills(engines=["kimi", "antigravity"], install_rules=False)
            self.assertEqual(["antigravity", "kimi"], result["skipped"])
            self.assertFalse((home / ".gemini").exists())

    def test_codex_reinstall_keeps_other_contract_hooks(self) -> None:
        # Crypto Contract adds its own handlers to ~/.codex/hooks.json; a reinstall must keep them.
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            crypto = {"type": "command", "command": "python -m crypto_contract.hooks_runner stop"}
            with patch.object(inst, "_home", lambda: home):
                inst.install_codex_hooks(str(home / "engine"))
                hooks_file = home / ".codex" / "hooks.json"
                data = json.loads(hooks_file.read_text(encoding="utf-8"))
                data["hooks"]["Stop"].append({"hooks": [crypto]})
                hooks_file.write_text(json.dumps(data), encoding="utf-8")
                inst.install_codex_hooks(str(home / "engine"))
            stop = json.loads(hooks_file.read_text(encoding="utf-8"))["hooks"]["Stop"]
            commands = [h["command"] for group in stop for h in group["hooks"]]
            self.assertIn(crypto["command"], commands)
            self.assertEqual(1, sum("error-contract" in c for c in commands))

    def test_unknown_engine(self) -> None:
        with self.assertRaises(ValueError):
            inst.install_skills(engines=["ollama"])

    def test_zcode_skill_rules_and_hooks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            config = home / ".zcode" / "cli" / "config.json"
            config.parent.mkdir(parents=True)
            other = {"type": "process", "command": "python", "args": ["-m", "crypto_contract.hooks_runner", "stop"]}
            config.write_text(json.dumps({"plugins": {"x": True}, "hooks": {"events": {"Stop": [{"hooks": [other]}]}}}),
                              encoding="utf-8")
            with patch.object(inst, "_home", lambda: home):
                for _ in range(2):  # idempotent
                    result = inst.install_skills(engines=["zcode"])
            self.assertEqual("merged", result["hooks"]["zcode"]["status"])
            data = json.loads(config.read_text(encoding="utf-8"))
            self.assertEqual({"x": True}, data["plugins"])
            self.assertIs(True, data["hooks"]["enabled"])
            self.assertEqual({"SessionStart", "PostToolUse", "Stop"}, set(data["hooks"]["events"]))
            handlers = [h for group in data["hooks"]["events"]["Stop"] for h in group["hooks"]]
            self.assertEqual(2, len(handlers))
            self.assertIn(other, handlers)
            self.assertTrue((home / ".zcode/skills/error-contract/SKILL.md").is_file())
            self.assertIn("ERROR_CONTRACT_BEGIN", (home / ".zcode/AGENTS.md").read_text(encoding="utf-8"))

    def test_zcode_hooks_switched_off_by_the_user_stay_off(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            config = home / ".zcode" / "cli" / "config.json"
            config.parent.mkdir(parents=True)
            config.write_text(json.dumps({"hooks": {"enabled": False}}), encoding="utf-8")
            with patch.object(inst, "_home", lambda: home):
                self.assertIn("does not run", inst.install_zcode_hooks(str(home))["status"])
            self.assertIs(False, json.loads(config.read_text(encoding="utf-8"))["hooks"]["enabled"])


def run_hook(name: str, event: dict) -> str:
    out = io.StringIO()
    with patch("sys.stdin", io.StringIO(json.dumps(event))), patch("sys.stdout", out):
        hooks_runner._EMITTED = False
        hooks_runner.main([name])
    return out.getvalue()


class AntigravityHooks(unittest.TestCase):
    def test_payload_shape_is_understood(self) -> None:
        event = {"conversationId": "c1", "cwd": "/w",
                 "toolCall": {"name": "write_to_file", "args": {"TargetFile": "/w/a.py"}}}
        self.assertTrue(hooks_runner._is_antigravity(event))
        self.assertEqual("c1", hooks_runner._session_id(event))
        self.assertEqual("write_to_file", hooks_runner._tool_name(event))
        self.assertEqual(["/w/a.py"], hooks_runner._paths_from_tool("write_to_file", hooks_runner._tool_input(event)))
        self.assertTrue(hooks_runner._is_edit_tool("replace_file_content"))

    def test_always_answers_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = run_hook("stop", {"conversationId": "c2", "cwd": tmp, "terminationReason": "USER_CANCELED"})
            self.assertEqual({}, json.loads(out))
            with patch.object(hooks_runner, "mark_edit"):
                out = run_hook("post_tool_use", {"conversationId": "c2", "cwd": tmp,
                                                 "toolCall": {"name": "view_file", "args": {}}})
            self.assertEqual({}, json.loads(out))

    def test_stop_blocks_with_continue(self) -> None:
        state = {"dirty": ["a.py"], "preflight": {"status": "known"}, "workspace_root": None}
        with tempfile.TemporaryDirectory() as tmp:
            state["workspace_root"] = str(Path(tmp).resolve())
            with patch.object(hooks_runner, "is_code_project", return_value=True), \
                 patch.object(hooks_runner, "load_session_state", return_value=state), \
                 patch.object(hooks_runner, "save_session_state"), \
                 patch.object(hooks_runner, "gate", return_value={"ok": False, "summary": "new finding"}):
                out = run_hook("stop", {"conversationId": "c3", "cwd": tmp, "terminationReason": "NO_TOOL_CALL"})
        self.assertEqual({"decision": "continue", "reason": "new finding"}, json.loads(out))


if __name__ == "__main__":
    unittest.main()
