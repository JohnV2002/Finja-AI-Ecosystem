"""
======================================================================
                         Error Contract
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  test_rules.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 1.7.0
  Description:
    One test per scanner rule and language, baseline stability, gate and hooks.

  New in v1.6.0:
    • Rule tests for Python, JS/TS, Java, Kotlin and C#
    • Baseline keys survive line shifts; legacy baselines migrate
    • Claude Code hooks merge into settings.json; gate failures block once

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License.

======================================================================
"""

from __future__ import annotations

import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from error_contract import ambient, hooks_runner, install_skills
from error_contract.event import error_event, stable_fingerprint, validate_error_event
from error_contract.models import Finding, ProjectProfile, ScanReport
from error_contract.scanner import scan_brace_text, scan_project, scan_python_text, source_codes

HERE = Path(__file__).resolve().parent


def rules_of(findings: list[Finding]) -> list[tuple[str, int]]:
    return [(f.rule, f.line) for f in findings]


def py(source: str) -> list[tuple[str, int]]:
    return rules_of(scan_python_text("app.py", source, "DEMO"))


def brace(source: str, language: str, rel: str = "src/x") -> list[tuple[str, int]]:
    return rules_of(scan_brace_text(rel, source, "DEMO", language))


class PythonRules(unittest.TestCase):
    def test_bare_except_inline_and_block(self) -> None:
        self.assertIn(("bare_except", 3), py("try:\n    a()\nexcept: pass\n"))
        self.assertIn(("bare_except", 3), py("try:\n    a()\nexcept:\n    log()\n"))

    def test_bare_except_with_reraise_is_fine(self) -> None:
        self.assertEqual([], py("try:\n    a()\nexcept:\n    cleanup()\n    raise\n"))

    def test_swallowed_inline_block_tuple_and_suppress(self) -> None:
        self.assertIn(("swallowed_exception", 3), py("try:\n    a()\nexcept Exception: pass\n"))
        self.assertIn(("swallowed_exception", 3), py("try:\n    a()\nexcept Exception:\n    pass\n"))
        self.assertIn(("swallowed_exception", 3), py("try:\n    a()\nexcept (ValueError, Exception) as err:\n    ...\n"))
        self.assertIn(("swallowed_exception", 1), py("with contextlib.suppress(OSError, Exception):\n    a()\n"))

    def test_narrow_except_pass_is_fine(self) -> None:
        self.assertEqual([], py("try:\n    a()\nexcept FileNotFoundError:\n    pass\n"))
        self.assertEqual([], py("with suppress(FileNotFoundError):\n    a()\n"))

    def test_except_print_and_unstructured(self) -> None:
        self.assertIn(("except_print", 3), py("try:\n    a()\nexcept Exception as e:\n    print(e)\n"))
        self.assertIn(("broad_except_unstructured", 3),
                      py("try:\n    a()\nexcept Exception as e:\n    log.error(f'failed {e}')\n"))

    def test_structured_handling_is_fine(self) -> None:
        self.assertEqual([], py("try:\n    a()\nexcept Exception as e:\n    raise ToolError(cause=e) from e\n"))
        self.assertEqual([], py("try:\n    a()\nexcept Exception:\n    log.exception('DEMO-500 failed')\n"))
        self.assertEqual([], py("try:\n    a()\nexcept Exception:\n    conn.close()\n"))

    def test_generic_raise_traceback_and_print(self) -> None:
        self.assertIn(("generic_raise", 1), py("raise RuntimeError('broken')\n"))
        self.assertIn(("traceback_print", 1), py("traceback.print_exc()\n"))
        found = scan_python_text("app.py", "print(err)\nprint('hi')\n", "DEMO")
        self.assertEqual([("raw_print", "high"), ("raw_print", "medium")], [(f.rule, f.severity) for f in found])

    def test_cli_prints_are_softer(self) -> None:
        found = scan_python_text("cli.py", "print('done')\n", "DEMO", cli=True)
        self.assertEqual("low", found[0].severity)

    def test_inline_allow_needs_rule_and_reason(self) -> None:
        source = "try:\n    a()\n# error-contract: allow swallowed_exception best-effort cache warmup\nexcept Exception:\n    pass\n"
        self.assertEqual([], py(source))
        self.assertIn(("swallowed_exception", 4), py(source.replace(" best-effort cache warmup", "")))


class BraceRules(unittest.TestCase):
    def test_comment_runs_stay_fast(self) -> None:
        source = "try { a(); } catch (e) { " + "//" * 5000 + "\n" + "/**/" * 5000 + " x"
        start = time.perf_counter()
        brace(source, "javascript")
        py("except" + " " * 20000 + "x")
        self.assertLess(time.perf_counter() - start, 2.0)

    def test_js_empty_catch_forms(self) -> None:
        self.assertIn(("empty_catch", 1), brace("try { a(); } catch { }\n", "javascript"))
        self.assertIn(("empty_catch", 3), brace("try {\n  a();\n} catch (e) {\n  // ignore\n}\n", "javascript"))

    def test_js_promise_swallow_and_console(self) -> None:
        self.assertIn(("swallowed_promise", 1), brace("load().catch(() => {});\n", "javascript"))
        self.assertIn(("swallowed_promise", 1), brace("load().catch(() => null);\n", "javascript"))
        self.assertIn(("console_log", 1), brace("console.error(err);\n", "javascript"))
        self.assertEqual([], brace("load().catch((err) => report(err));\n", "javascript"))

    def test_js_unstructured_catch_and_generic_throw(self) -> None:
        self.assertIn(("broad_except_unstructured", 1), brace("} catch (e) {\n  return null;\n}\n", "javascript"))
        self.assertIn(("generic_raise", 1), brace("throw new Error('bad');\n", "javascript"))

    def test_java_rules(self) -> None:
        java = ("try { a(); } catch (Exception e) { }\n"
                "try { a(); } catch (Exception e) { e.printStackTrace(); }\n"
                "System.out.println(\"failed \" + e);\n"
                "throw new RuntimeException(\"x\");\n")
        found = brace(java, "java")
        for expected in (("empty_catch", 1), ("traceback_print", 2), ("raw_print", 3), ("generic_raise", 4)):
            self.assertIn(expected, found)

    def test_java_narrow_or_rethrowing_catch_is_fine(self) -> None:
        self.assertEqual([], brace("} catch (IOException exc) {\n  throw new ConfigError(\"read\", exc);\n}\n", "java"))
        self.assertEqual([], brace("} catch (Exception exc) {\n  LOG.warn(\"MSR-800\", exc);\n}\n", "java"))

    def test_kotlin_and_csharp(self) -> None:
        self.assertIn(("empty_catch", 1), brace("try { a() } catch (e: Exception) {}\n", "kotlin"))
        self.assertIn(("broad_except_unstructured", 1), brace("} catch (e: Throwable) {\n  return\n}\n", "kotlin"))
        self.assertIn(("empty_catch", 1), brace("try { A(); } catch (Exception) { }\n", "csharp"))
        self.assertIn(("raw_print", 1), brace("Console.WriteLine(ex);\n", "csharp"))
        self.assertIn(("generic_raise", 1), brace("throw new Exception(\"x\");\n", "csharp"))

    def test_gradle_script_prints_are_low(self) -> None:
        found = scan_brace_text("build.gradle.kts", "println(\"version\")\n", "DEMO", "kotlin")
        self.assertEqual("low", found[0].severity)

    def test_source_codes_from_java(self) -> None:
        java = ("public static final class ConfigError extends MsrException {\n"
                "    public static final int CODE_NUM = 100;\n}\n")
        codes = source_codes("Err.java", java)
        self.assertEqual([("ConfigError", 100, 1)], [(c.class_name, c.code_num, c.source_line) for c in codes])


class ProjectScan(unittest.TestCase):
    def test_unchecked_languages_are_reported(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "main.go").write_text("package main\n", encoding="utf-8")
            (root / "Main.java").write_text("class Main {}\n", encoding="utf-8")
            report = scan_project(root, prefix="DEMO")
            unchecked = [f for f in report.findings if f.rule == "language_unchecked"]
            self.assertEqual(1, len(unchecked))
            self.assertIn("Go", unchecked[0].message)
            self.assertTrue(any(n.startswith("Checked: java 1") for n in report.profile.notes))

    def test_project_under_a_build_folder_is_scanned(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "build" / "proj"
            (root / "dist").mkdir(parents=True)
            (root / "app.py").write_text("try:\n    a()\nexcept: pass\n", encoding="utf-8")
            (root / "dist" / "gen.py").write_text("try:\n    a()\nexcept: pass\n", encoding="utf-8")
            paths = {f.path for f in scan_project(root, prefix="DEMO").findings if f.rule == "bare_except"}
            self.assertEqual({"app.py"}, paths)

    def test_json_output_is_utf8_when_piped(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "app.py").write_text("print('→ done')\n", encoding="utf-8")
            env = {**os.environ, "PYTHONPATH": str(HERE), "PYTHONIOENCODING": "cp1252"}
            run = subprocess.run([sys.executable, "-m", "error_contract", "scan", tmp, "--json", "--prefix", "DEMO"],
                                 capture_output=True, env=env, cwd=tmp, timeout=120)
            self.assertNotIn(b"UnicodeEncodeError", run.stderr)
            data = json.loads(run.stdout.decode("utf-8"))
            self.assertIn("→", json.dumps(data, ensure_ascii=False))


class BaselineKeys(unittest.TestCase):
    def _report(self, findings: list[Finding]) -> ScanReport:
        return ScanReport(profile=ProjectProfile(root=".", prefix="DEMO"), findings=findings)

    def test_keys_ignore_line_shifts(self) -> None:
        source = "try:\n    a()\nexcept Exception:\n    pass\n"
        before = ambient.finding_keys(scan_python_text("app.py", source, "DEMO"))
        after = ambient.finding_keys(scan_python_text("app.py", "import os\n" + source, "DEMO"))
        self.assertEqual(before, after)

    def test_a_second_identical_finding_is_new(self) -> None:
        once = "print(err)\n"
        before = set(ambient.finding_keys(scan_python_text("app.py", once, "DEMO")))
        after = ambient.finding_keys(scan_python_text("app.py", once + once, "DEMO"))
        self.assertEqual(1, len([k for k in after if k not in before]))

    def test_legacy_baseline_is_migrated(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            found = scan_python_text("app.py", "print(err)\n", "DEMO")
            path = ambient.baseline_path(root)
            path.write_text(json.dumps({"keys": [ambient.legacy_key(f) for f in found]}), encoding="utf-8")
            debt = ambient.baseline_debt(root, self._report(found))
            self.assertEqual(set(ambient.finding_keys(found)), debt)
            self.assertEqual(ambient.BASELINE_VERSION, json.loads(path.read_text(encoding="utf-8"))["version"])

    def test_edited_paths_are_exact_and_relative(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            edited = ambient._edited_relative([root], ["", str(root / "src" / "app.py"), "./lib/a.py",
                                                      "/elsewhere/x.py", "../up.py", None])
            self.assertEqual({"src/app.py", "lib/a.py"}, edited)

    def test_edited_paths_match_the_unresolved_root_too(self) -> None:
        # Z: can resolve to a UNC share; hook paths keep the drive letter.
        # github-contract: allow private_path fixture drive and share roots for path matching
        roots = [Path("Z:/proj"), Path("//nas/share/proj")]
        # github-contract: allow private_path fixture drive and share paths for path matching
        edited = ambient._edited_relative(roots, ["Z:/proj/a.py", "//nas/share/proj/b.py", "Y:/proj/c.py"])
        self.assertEqual({"a.py", "b.py"}, edited)


class Gate(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name) / "home"
        self.root = Path(self.tmp.name) / "proj"
        self.root.mkdir()
        (self.root / "pyproject.toml").write_text("[project]\nname='p'\n", encoding="utf-8")
        self.patch = mock.patch.object(Path, "home", return_value=self.home)
        self.patch.start()

    def tearDown(self) -> None:
        self.patch.stop()
        self.tmp.cleanup()

    def _edit(self, name: str, text: str) -> None:
        (self.root / name).write_text(text, encoding="utf-8")
        ambient.mark_edit(path=str(self.root / name), tool_name="Edit", session_id="s", workspace_root=str(self.root))

    def test_late_seeded_baseline_never_absorbs_this_session(self) -> None:
        (self.root / "old.py").write_text("print(err)\n", encoding="utf-8")
        self._edit("new.py", "print(err)\n")
        result = ambient.gate(self.root, session_id="s")
        self.assertFalse(result["ok"])
        self.assertEqual(["new.py"], [f["path"] for f in result["new_findings"]])

    def test_old_debt_in_an_edited_file_stays_baseline_after_shift(self) -> None:
        (self.root / "app.py").write_text("print(err)\n", encoding="utf-8")
        ambient.save_baseline(self.root, scan_project(self.root, prefix="DEMO"))
        self._edit("app.py", "import os\n\nprint(err)\n")
        self.assertTrue(ambient.gate(self.root, session_id="s")["ok"])

    def test_stop_blocks_once_when_the_gate_crashes(self) -> None:
        self._edit("app.py", "x = 1\n")
        event = {"session_id": "s", "cwd": str(self.root), "hook_event_name": "Stop"}
        with mock.patch.object(hooks_runner, "gate", side_effect=RuntimeError("boom")), \
                mock.patch.object(hooks_runner, "preflight"):
            out = io.StringIO()
            with redirect_stdout(out):
                hooks_runner.handle_stop(event)
            self.assertEqual("block", json.loads(out.getvalue())["decision"])
            self.assertIn("RuntimeError", json.loads(out.getvalue())["reason"])
            out = io.StringIO()
            with redirect_stdout(out):
                hooks_runner.handle_stop({**event, "stop_hook_active": True})
            self.assertEqual("", out.getvalue())


class ClaudeHooks(unittest.TestCase):
    def test_merge_keeps_user_hooks_and_replaces_ours(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            settings = home / ".claude" / "settings.json"
            settings.parent.mkdir(parents=True)
            settings.write_text(json.dumps({"model": "x", "hooks": {"Stop": [
                {"hooks": [{"type": "command", "command": "my-own-hook"}]},
                {"hooks": [{"type": "command", "command": "\"old\\error-contract-hook.cmd\" stop"}]},
            ]}}), encoding="utf-8")
            with mock.patch.object(install_skills, "_home", return_value=home):
                install_skills.install_claude_hooks("ENGINE")
                install_skills.install_claude_hooks("ENGINE")
            data = json.loads(settings.read_text(encoding="utf-8"))
            self.assertEqual("x", data["model"])
            stop = [h["command"] for g in data["hooks"]["Stop"] for h in g["hooks"]]
            self.assertEqual(2, len(stop))
            self.assertIn("my-own-hook", stop)
            self.assertEqual({"SessionStart", "PostToolUse", "Stop"}, set(data["hooks"]))

    def test_broken_settings_are_left_alone(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            settings = home / ".claude" / "settings.json"
            settings.parent.mkdir(parents=True)
            settings.write_text("{ not json", encoding="utf-8")
            with mock.patch.object(install_skills, "_home", return_value=home):
                result = install_skills.install_claude_hooks("ENGINE")
            self.assertIn("skipped", result["status"])
            self.assertEqual("{ not json", settings.read_text(encoding="utf-8"))


class ErrorEvent(unittest.TestCase):
    def test_event_has_only_the_four_fields(self) -> None:
        event = error_event("DEMO-500", module="tools", affected_file="src/app.py", line=12, function="run")
        self.assertEqual({"code", "fingerprint", "affected_file", "line"}, set(event))
        self.assertEqual([], validate_error_event(event))

    def test_private_data_is_rejected(self) -> None:
        # github-contract: allow private_path fixture proving absolute paths are rejected
        problems = validate_error_event({"code": "DEMO-500", "fingerprint": "abc", "affected_file": "C:/Users/x/app.py",
                                         "line": 1, "message": "secret"})
        self.assertIn("unexpected field message", problems)
        self.assertIn("affected_file must be project-relative", problems)
        line_zero = validate_error_event({"code": "DEMO-500", "fingerprint": "abc", "affected_file": "a.py", "line": 0})
        self.assertEqual(["line must be a positive integer (the collector rejects 0)"], line_zero)

    def test_fingerprint_matches_the_analytics_sender(self) -> None:
        sender = HERE.parent / "analytics-contract" / "analytics_contract" / "sender_template.py"
        if not sender.is_file():
            self.skipTest("analytics-contract is not next to error-contract")
        spec = importlib.util.spec_from_file_location("analytics_sender_probe", sender)
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        try:
            spec.loader.exec_module(module)
        finally:
            sys.modules.pop(spec.name, None)
        for kind in ("RuntimeError", "ConfigurationError", "AuthenticationError"):
            args = ("DEMO-500", "tools", "src/app.py", "run", kind)
            self.assertEqual(module.stable_fingerprint(*args), stable_fingerprint(*args))


if __name__ == "__main__":
    unittest.main()
