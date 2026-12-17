"""
======================================================================
                         GitHub Contract
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  test_antigravity.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 1.3.0
  Description:
    Kimi and Antigravity installs, Antigravity hook payloads.

  New in v1.3.0:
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
