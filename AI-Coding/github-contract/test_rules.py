"""
======================================================================
                         GitHub Contract
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  github-contract / test_rules
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 1.5.0
  Description: Regression tests for every rule: leaks, exceptions,
               manifests, file types, robustness, gate and Stop hook.

  New in v1.5.0:
    - Claude Code gate: only session edits, other modules, loop guard

  New in v1.4.1:
    • Regression test for escape sequences mistaken as paths

  New in v1.4.0:
    - First suite for the 1.4.0 rules (Phase 6 inspection findings)

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License.

======================================================================
"""

from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from github_contract import hooks_runner, scanner
from github_contract.cli import main
from github_contract.headers import COMMENT_STYLES, build_comment_header, extract_version, has_ecosystem_header
from github_contract.rules import is_placeholder, path_hit, secret_hits

# Fake secrets are assembled at runtime so this file never carries a token-shaped literal.
GH_TOKEN = "gh" + "p_" + "Ab3" * 12
OPENAI_KEY = "sk-" + "proj-" + "Q7w" * 12
DISCORD_TOKEN = "M" + "Tk4" * 8 + ".Gx" + "Yz1A" + "." + "cD9" * 10
REAL_VALUE = "Zq8" + "Lp4Kx2Rm9"
HEADER = '"""\nProject: Probe\nAuthor: J. Apps\nVersion: 1.0.0\nCopyright (c) 2026 J. Apps\n"""\n'


def rules_for(line: str) -> list[str]:
    return [rule.rule for rule in secret_hits(line)]


class SecretRules(unittest.TestCase):
    def test_provider_tokens(self) -> None:
        for line in (f'GH = "{GH_TOKEN}"', f"OPENAI_API_KEY={OPENAI_KEY}", f"token: {DISCORD_TOKEN}",
                     "AKIA" + "ABCDEFGHIJKLMNOP"):
            self.assertIn("provider_token", rules_for(line), line)

    def test_every_private_key_block(self) -> None:
        for kind in ("", "RSA ", "EC ", "DSA ", "OPENSSH ", "ENCRYPTED ", "PGP "):
            line = f"-----BEGIN {kind}PRIVATE KEY{' BLOCK' if kind == 'PGP ' else ''}-----"
            self.assertEqual(["private_key_block"], rules_for(line), line)

    def test_credentials_in_any_url(self) -> None:
        for scheme in ("postgresql", "postgres", "mysql", "redis", "amqp", "mongodb+srv", "https"):
            self.assertIn("url_credentials", rules_for(f'"{scheme}://admin:{REAL_VALUE}@db.example.org/x"'))
        self.assertEqual([], rules_for('"postgresql://db.example.org/app"'))
        self.assertEqual([], rules_for('"postgresql://user:${DB_PASSWORD}@db/app"'))

    def test_assignments_and_env_files(self) -> None:
        self.assertIn("hardcoded_secret", rules_for(f'password = "{REAL_VALUE}"'))
        self.assertIn("env_secret", rules_for(f"DISCORD_TOKEN={REAL_VALUE}"))
        self.assertIn("env_secret", rules_for(f"  - API_KEY={REAL_VALUE}"))
        for line in ('DISCORD_TOKEN_PATTERN = re.compile(', 'API_KEY=${API_KEY}', 'token = os.environ["TOKEN"]',
                     'password = "<set me>"', 'api_key = "your_api_key_here"', "POSTGRES_PASSWORD='{shared}'",
                     'access_token = "access_token"'):
            self.assertEqual([], rules_for(line), line)

    def test_a_comment_word_no_longer_hides_a_secret(self) -> None:
        self.assertIn("hardcoded_secret", rules_for(f'api_key = "{REAL_VALUE}"  # example override'))
        self.assertTrue(is_placeholder("example-key-123"))
        self.assertFalse(is_placeholder(REAL_VALUE))


class PathRules(unittest.TestCase):
    def test_private_paths_addresses_and_hosts(self) -> None:
        cases = {"C:" + "\\Users\\me\\proj": "private_path", "\\\\" + "NAS\\share\\x": "private_path",
                 "/home/" + "me/app": "private_path", "192.168." + "1.5": "lan_address",
                 "100.64." + "12.7": "lan_address", "fd12:" + "3456::1": "lan_address", "fe80" + "::1": "lan_address",
                 "truenas" + ".local": "lan_host", "watch.japps" + ".internal": "lan_host"}
        for line, kind in cases.items():
            self.assertEqual(kind, path_hit(line), line)

    def test_public_and_generic_names_pass(self) -> None:
        for line in ("https://api.github.com/users/octocat", "path/to/project", ".claude/settings" + ".local.json",
                     '"host.docker' + '.internal"', "8.8.8.8", "100.128.0.1", "%USERPROFILE%\\tools"):
            self.assertIsNone(path_hit(line), line)

    def test_escape_sequences_are_not_paths(self) -> None:
        for line in ('py("try:\\n    a()\\nexcept Exception as e:\\n    print(e)\\n")',
                     '"command": "\\"old\\\\error-contract-hook.cmd\\" stop"'):
            self.assertIsNone(path_hit(line), line)
        for line in ('"D:' + '\\\\Games\\\\x"', 'r"D:' + '\\Games"', '"\\\\\\\\' + 'NAS\\\\share"'):
            self.assertEqual("private_path", path_hit(line), line)


class Repo(unittest.TestCase):
    """A throwaway git repository with a GitHub remote."""

    def setUp(self) -> None:
        if shutil.which("git") is None:
            self.skipTest("git not installed")
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        subprocess.run(["git", "remote", "add", "origin", "https://github.com/example/probe.git"], cwd=self.root,
                       check=True)
        self.write("README.md", "# Probe v1.0.0\n\n## License\n\nMIT\n\n## Support\n\ncontact@example.org\n")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def write(self, rel: str, text: str, encoding: str = "utf-8") -> Path:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding=encoding)
        return path

    def rules(self, version: str = "1.0.0", **kw) -> list[str]:
        return [f.rule for f in scanner.scan_module(self.root, expected_version=version, **kw)[1]]


class ScanTests(Repo):
    def test_committed_env_file_and_template(self) -> None:
        self.write(".env", f"DISCORD_TOKEN={REAL_VALUE}\n")
        self.write(".env.example", "DISCORD_TOKEN=change-me\n")
        found = scanner.scan_module(self.root, expected_version="1.0.0")[1]
        self.assertEqual({".env"}, {f.path for f in found if f.rule == "env_file_committed"})
        self.write(".gitignore", ".env\n")
        self.assertNotIn("env_file_committed", self.rules())

    def test_inline_allow_needs_a_reason_and_config_entries_too(self) -> None:
        self.write("a.py", HEADER + 'IP = "192.168.' + '1.5"  # github-contract: allow lan_address\n')
        self.assertIn("lan_address", self.rules())
        self.write("a.py", HEADER + '# github-contract: allow lan_address fixture for the LAN classifier\n'
                   'IP = "192.168.' + '1.5"\n')
        self.assertNotIn("lan_address", self.rules())
        self.write("b.py", HEADER + 'IP = "10.0.' + '0.7"\n')
        self.write("github_contract.json", json.dumps({"scan_exclude": [{"path": "b.py"}]}))
        self.assertIn("invalid_scan_exclude", self.rules())
        self.assertIn("lan_address", self.rules())
        self.write("github_contract.json", json.dumps({"exceptions": [
            {"rule": "lan_address", "path": "b.py", "reason": "documented test network"}]}))
        self.assertNotIn("lan_address", self.rules())

    def test_folders_named_cache_are_scanned(self) -> None:
        self.write("app/cache/leak.py", HEADER + f'api_key = "{REAL_VALUE}"\n')
        self.assertIn("hardcoded_secret", self.rules())

    def test_manifest_versions(self) -> None:
        self.write("pyproject.toml", '# Version: 1.0.0 Project: P Author: J. Apps\n[project]\nname = "p"\n'
                   'version = "0.9.0"\n\n[tool.other]\nversion = "5.5.5"\n')
        self.write("package.json", '{"name": "p", "version": "0.8.0"}')
        self.write("gradle.properties", "# Project: P Author: J. Apps Version: 1.0.0\nversion=0.7.0\n")
        self.write("build.gradle.kts", '// Project: P Author: J. Apps Version: 1.0.0\nversion = "1.0.0"\n')
        drift = [f for f in scanner.scan_module(self.root, expected_version="1.0.0")[1]
                 if f.rule == "manifest_version_drift"]
        self.assertEqual({("pyproject.toml", 4), ("package.json", 1), ("gradle.properties", 2)},
                         {(f.path, f.line) for f in drift})
        self.assertIn("manifest_version_drift", self.rules(version=""))  # target falls back to pyproject

    def test_kotlin_and_gradle_need_headers(self) -> None:
        self.write("app/Main.kt", "class Main\n")
        self.write("settings.gradle.kts", 'rootProject.name = "p"\n')
        found = {f.path for f in scanner.scan_module(self.root, expected_version="1.0.0")[1]
                 if f.rule == "missing_header"}
        self.assertEqual({"app/Main.kt", "settings.gradle.kts"}, found)

    def test_utf16_large_and_secret_echo(self) -> None:
        self.write("s.ps1", HEADER + f'$password = "{REAL_VALUE}"\n', encoding="utf-16")
        self.assertIn("hardcoded_secret", self.rules())
        with patch.object(scanner, "MAX_TEXT_BYTES", 10):
            self.assertIn("large_file_skipped", self.rules())
        out = io.StringIO()
        with patch("sys.stdout", out):
            main(["scan", str(self.root), "--version", "1.0.0"])
        self.assertNotIn(REAL_VALUE, out.getvalue())

    def test_readme_needs_real_license_support_and_title_version(self) -> None:
        self.write("README.md", "# Probe\n\nPlease submit issues; rate limit 1.2.3 applies.\n")
        found = set(self.rules())
        self.assertLessEqual({"readme_missing_license", "readme_missing_support", "readme_missing_version"}, found)

    def test_gate_only_reports_changed_files(self) -> None:
        self.write("old.py", HEADER + 'IP = "10.1.' + '2.3"\n')
        subprocess.run(["git", "add", "-A"], cwd=self.root, check=True)
        subprocess.run(["git", "-c", "user.email=t@example.org", "-c", "user.name=t", "commit", "-qm", "x"],
                       cwd=self.root, check=True)
        self.assertEqual([], scanner.changed_files(self.root))
        self.write("new.py", HEADER + 'IP = "10.4.' + '5.6"\n')
        self.assertEqual(["new.py"], scanner.changed_files(self.root))
        out = io.StringIO()
        with patch("sys.stdout", out):
            code = main(["gate", str(self.root), "--version", "1.0.0"])
        self.assertEqual(1, code)
        self.assertIn("new.py", out.getvalue())
        self.assertNotIn("old.py", out.getvalue())


def run_stop(event: dict) -> dict:
    out = io.StringIO()
    with patch("sys.stdin", io.StringIO(json.dumps(event))), patch("sys.stdout", out):
        hooks_runner._EMITTED = False
        hooks_runner.main(["stop"])
    text = out.getvalue().strip()
    return json.loads(text) if text else {}


class StopHook(Repo):
    def test_a_single_high_finding_blocks(self) -> None:
        self.write("a.py", HEADER + 'IP = "192.168.' + '7.7"\n')
        self.assertEqual("block", run_stop({"cwd": str(self.root)}).get("decision"))

    def test_clean_changes_pass_and_crash_blocks_once(self) -> None:
        self.write("a.py", HEADER)
        self.assertEqual({}, run_stop({"cwd": str(self.root)}))
        with patch.object(hooks_runner, "scan_module", side_effect=RuntimeError("boom")):
            self.assertEqual("block", run_stop({"cwd": str(self.root)}).get("decision"))
            self.assertEqual({}, run_stop({"cwd": str(self.root), "stop_hook_active": True}))


class ClaudeHook(Repo):
    """PostToolUse marks, stop_edited gates; the session folder is deliberately another one."""

    def setUp(self) -> None:
        super().setUp()
        self.home = tempfile.TemporaryDirectory()
        self.addCleanup(self.home.cleanup)
        env = patch.dict(os.environ, {"GITHUB_CONTRACT_HOME": self.home.name})
        env.start()
        self.addCleanup(env.stop)

    def hook(self, name: str, **event) -> dict:
        out = io.StringIO()
        payload = json.dumps({"session_id": "s", "cwd": self.home.name, **event})
        with patch("sys.stdin", io.StringIO(payload)), patch("sys.stdout", out):
            hooks_runner._EMITTED = False
            hooks_runner.main([name])
        return json.loads(out.getvalue()) if out.getvalue() else {}

    def edit(self, rel: str) -> None:
        self.hook("post_tool_use", tool_name="Edit", tool_input={"file_path": str(self.root / rel)})

    def test_only_files_edited_in_the_session_block(self) -> None:
        bad = HEADER + 'IP = "192.168.' + '7.7"\n'
        self.write("user_wip.py", bad)
        self.assertEqual({}, self.hook("stop_edited"))
        self.write("clean.py", HEADER)
        self.edit("clean.py")
        self.assertEqual({}, self.hook("stop_edited"))
        self.write("mine.py", bad)
        self.edit("mine.py")
        answer = self.hook("stop_edited")
        self.assertEqual("block", answer["decision"])
        self.assertIn("mine.py", answer["reason"])
        self.assertNotIn("user_wip.py", answer["reason"])
        self.write("mine.py", HEADER)
        self.assertEqual({}, self.hook("stop_edited"))

    def test_loop_guard_resets_on_a_new_edit(self) -> None:
        self.write("mine.py", HEADER + 'IP = "192.168.' + '7.7"\n')
        self.edit("mine.py")
        got = [bool(self.hook("stop_edited")) for _ in range(4)]
        self.assertEqual([True, True, True, False], got)
        self.edit("mine.py")
        self.assertTrue(self.hook("stop_edited"))

    def test_crash_blocks_once_and_files_outside_git_pass(self) -> None:
        self.write("mine.py", HEADER)
        self.edit("mine.py")
        with patch.object(hooks_runner, "scan_module", side_effect=RuntimeError("boom")):
            self.assertEqual("block", self.hook("stop_edited")["decision"])
            self.assertEqual({}, self.hook("stop_edited", stop_hook_active=True))
        loose = Path(self.home.name) / "loose.py"
        loose.write_text('IP = "192.168.' + '7.7"\n', encoding="utf-8")
        self.hook("post_tool_use", session_id="t", tool_input={"file_path": str(loose)})
        self.assertEqual({}, self.hook("stop_edited", session_id="t"))


class HeaderKinds(unittest.TestCase):
    def test_every_comment_style_is_a_valid_header(self) -> None:
        for style in COMMENT_STYLES:
            text = build_comment_header(style=style, title="T", module="m", version="1.4.0", description="d")
            self.assertTrue(has_ecosystem_header(text), style)
            self.assertEqual("1.4.0", extract_version(text), style)


if __name__ == "__main__":
    unittest.main()
