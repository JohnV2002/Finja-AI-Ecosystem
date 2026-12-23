"""
======================================================================
                         GitHub Contract
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  test_antigravity.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 1.5.0
  Description:
    Kimi and Antigravity installs, Antigravity hook payloads.

  New in v1.5.0:
    - Claude Code hooks: merge keeps foreign settings, stays idempotent

  New in v1.4.0:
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

from github_contract import hooks_runner
from github_contract import install_skills as inst


class Install(unittest.TestCase):
    def test_antigravity_plugin_and_kimi_skill(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / ".gemini").mkdir()
            appdata = home / "AppData" / "Roaming"
            (appdata / "kimi-desktop" / "daimon-share" / "daimon").mkdir(parents=True)
            with patch.object(inst, "_home", lambda: home), patch.dict(os.environ, {"APPDATA": str(appdata)}):
                result = inst.install_skills(engines=["kimi", "antigravity"])
            plugin = home / ".gemini" / "config" / "plugins" / "github-contract"
            self.assertTrue((plugin / "skills" / "github-contract" / "SKILL.md").is_file())
            self.assertTrue((plugin / "rules" / "AGENTS.md").read_text(encoding="utf-8").strip())
            hooks = json.loads((plugin / "hooks.json").read_text(encoding="utf-8"))["github-contract"]
            self.assertEqual({"SessionStart", "Stop"}, set(hooks))
            self.assertTrue((appdata / "kimi-desktop/daimon-share/daimon/skills/github-contract/SKILL.md").is_file())
            self.assertEqual([], result["skipped"])

    def test_missing_apps_are_skipped_and_unknown_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            with patch.object(inst, "_home", lambda: home), patch.dict(os.environ, {"APPDATA": str(home / "none")}):
                result = inst.install_skills(engines=["kimi", "antigravity"], install_hooks=False)
            self.assertEqual(["antigravity", "kimi"], result["skipped"])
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
            self.assertEqual({"SessionStart", "Stop"}, set(data["hooks"]["events"]))
            handlers = [h for group in data["hooks"]["events"]["Stop"] for h in group["hooks"]]
            self.assertEqual(2, len(handlers))
            self.assertIn(other, handlers)
            self.assertTrue((home / ".zcode/skills/github-contract/SKILL.md").is_file())
            self.assertIn("GITHUB_CONTRACT_BEGIN", (home / ".zcode/AGENTS.md").read_text(encoding="utf-8"))

    def test_claude_hooks_merge_and_keep_foreign_settings(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            settings = home / ".claude" / "settings.json"
            settings.parent.mkdir(parents=True)
            other = {"type": "command", "command": "python -m crypto_contract.hooks_runner stop"}
            settings.write_text(json.dumps({"theme": "dark", "hooks": {"Stop": [{"hooks": [other]}]}}), encoding="utf-8")
            with patch.object(inst, "_home", lambda: home):
                for _ in range(2):  # idempotent
                    self.assertEqual("merged", inst.install_claude_hooks(str(home))["status"])
                data = json.loads(settings.read_text(encoding="utf-8"))
                self.assertEqual("dark", data["theme"])
                self.assertEqual({"SessionStart", "PostToolUse", "Stop"}, set(data["hooks"]))
                handlers = [h for group in data["hooks"]["Stop"] for h in group["hooks"]]
                self.assertEqual(2, len(handlers))
                self.assertIn(other, handlers)
                settings.write_text("{broken", encoding="utf-8")
                self.assertIn("skipped", inst.install_claude_hooks(str(home))["status"])
            self.assertEqual("{broken", settings.read_text(encoding="utf-8"))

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
    def test_cancelled_or_continued_turns_pass(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            for extra in ({"terminationReason": "USER_CANCELED"}, {"continuationActive": True}):
                out = run_hook("stop", {"conversationId": "c", "cwd": tmp, **extra})
                self.assertEqual({}, json.loads(out))

    def test_session_start_injects_a_system_message(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / ".git").mkdir()
            out = json.loads(run_hook("session_start", {"conversationId": "c", "cwd": tmp}))
        text = out["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertIn("GitHub Contract", text)


if __name__ == "__main__":
    unittest.main()
