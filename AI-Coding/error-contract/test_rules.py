"""
======================================================================
                         Error Contract
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  test_rules.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 1.8.0
  Description:
    One test per scanner rule and language, baseline stability, gate and hooks.

  New in v1.8.0:
    • The Stop gate across several projects, and which tools count as an edit

  New in v1.7.1:
    • Workspace spellings (drive, share, link), foreign edits and the forced gate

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

from error_contract import ambient, cli, hooks_runner, install_skills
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

    def test_drive_letter_and_share_spellings_match_both_ways(self) -> None:
        # github-contract: allow private_path fixture drive and share for path matching
        share, targets = Path("//nas/share/proj"), {"z": "//nas/share", "y": "y:"}
        with mock.patch.object(ambient, "_drive_target", side_effect=lambda d: targets[d.lower()]):
            # github-contract: allow private_path fixture drive and share paths for path matching
            paths = ["Z:/proj/a.py", "z:\\proj\\src\\b.py", "Y:/proj/c.py", "Z:/project-two/d.py"]
            edited = ambient._edited_relative([share], paths)
        self.assertEqual({"a.py", "src/b.py"}, edited)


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

    def _alias(self) -> Path:
        """The project under a second spelling that resolves to the first, as Z: does to its share."""
        link = Path(self.tmp.name) / "drive"
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(self.tmp.name, str(link))
        else:
            link.symlink_to(self.tmp.name, target_is_directory=True)
        return link / "proj"

    def _old_debt(self) -> None:
        """A finding the (empty) baseline does not know, in a file nobody edits."""
        (self.root / "old.py").write_text("print(err)\n", encoding="utf-8")
        ambient._write_baseline(self.root, "DEMO", [])

    def _stop(self, cwd: Path) -> dict:
        out = io.StringIO()
        with redirect_stdout(out):
            hooks_runner.handle_stop({"session_id": "s", "cwd": str(cwd), "hook_event_name": "Stop"})
        return json.loads(out.getvalue() or "{}")

    def _hook_edit(self, cwd: Path, file: str, text: str) -> None:
        (cwd / file).write_text(text, encoding="utf-8")
        hooks_runner.handle_post_tool_use({"session_id": "s", "cwd": str(cwd), "hook_event_name": "PostToolUse",
                                           "tool_name": "Edit", "tool_input": {"file_path": str(cwd / file)}})

    def test_stop_ignores_old_findings_when_the_workspace_resolves_elsewhere(self) -> None:
        self._old_debt()
        alias = self._alias()
        self._hook_edit(alias, "new.py", "x = 1\n")
        self.assertEqual({}, self._stop(alias))

    def test_stop_still_blocks_new_findings_when_the_workspace_resolves_elsewhere(self) -> None:
        self._old_debt()
        alias = self._alias()
        self._hook_edit(alias, "new.py", "print(err)\n")
        answer = self._stop(alias)
        self.assertEqual("block", answer.get("decision"))
        self.assertIn("new.py:1", answer["reason"])
        self.assertNotIn("old.py", answer["reason"])

    def test_edits_in_another_project_never_mean_all_files(self) -> None:
        self._old_debt()
        ambient.mark_edit(path=str(Path(self.tmp.name) / "other" / "x.py"), tool_name="Edit", session_id="s")
        result = ambient.gate(self.root, session_id="s")
        self.assertTrue(result["skipped"])
        self.assertEqual("no_edits_in_this_project", result["reason"])
        self.assertTrue(ambient.load_session_state("s")["dirty"])  # the other project is still unchecked

    def test_relative_edits_stay_with_the_project_they_were_made_in(self) -> None:
        self._old_debt()
        other = Path(self.tmp.name) / "other"
        ambient.mark_edit(path="old.py", tool_name="apply_patch", session_id="s", workspace_root=str(other))
        self.assertEqual("no_edits_in_this_project", ambient.gate(self.root, session_id="s").get("reason"))
        ambient.mark_edit(path="old.py", tool_name="apply_patch", session_id="s", workspace_root=str(self.root))
        self.assertFalse(ambient.gate(self.root, session_id="s")["ok"])

    def test_an_edit_without_a_path_checks_all_files(self) -> None:
        self._old_debt()
        ambient.mark_edit(tool_name="Edit", session_id="s", workspace_root=str(self.root))
        result = ambient.gate(self.root, session_id="s")
        self.assertEqual("all files", result["scope"])
        self.assertFalse(result["ok"])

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


class StopAcrossProjects(unittest.TestCase):
    """The Stop gate checks every edited file in the project it lies in, not only the one of cwd."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        home = self.tmp / "home"
        self.here, self.there = self._project("here"), self._project("there")
        (home / ".error_contract").mkdir(parents=True)
        (home / ".error_contract" / "projects.json").write_text(json.dumps({"projects": [
            {"id": "here", "name": "here", "prefix": "HERE", "paths": [str(self.here)]},
            {"id": "there", "name": "there", "prefix": "THERE", "paths": [str(self.there)]}]}), encoding="utf-8")
        for patch in (mock.patch.object(Path, "home", return_value=home),
                      mock.patch.dict(os.environ, {"ERROR_CONTRACT_HOME": "", "ERROR_CONTRACT_REGISTRY": ""})):
            patch.start()
            self.addCleanup(patch.stop)

    def _project(self, name: str, *, baseline: bool = True, extra: str = "") -> Path:
        """A project with one old finding its baseline does not know."""
        root = self.tmp / name
        root.mkdir(parents=True)
        (root / "pyproject.toml").write_text(f"[project]\nname='{root.name}'\n{extra}", encoding="utf-8")
        (root / "old.py").write_text("print(err)\n", encoding="utf-8")
        if baseline:
            ambient._write_baseline(root, "DEMO", [])
        return root

    def _tool(self, tool: str, args: dict, cwd: Path | None = None) -> None:
        hooks_runner.handle_post_tool_use({"session_id": "s", "cwd": str(cwd or self.here), "tool_name": tool,
                                           "hook_event_name": "PostToolUse", "tool_input": args})

    def _edit(self, path: Path, text: str, tool: str = "Edit") -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        self._tool(tool, {"file_path": str(path)})

    def _stop(self, cwd: Path | None = None, **event) -> str:
        out = io.StringIO()
        with redirect_stdout(out):
            hooks_runner.handle_stop({"session_id": "s", "cwd": str(cwd or self.here),
                                      "hook_event_name": "Stop", **event})
        return json.loads(out.getvalue())["reason"] if out.getvalue() else ""

    def _dirty(self) -> bool:
        return ambient.load_session_state("s")["dirty"]

    def test_an_edit_in_another_project_is_gated_there(self) -> None:
        self._edit(self.there / "src" / "new.py", "print(err)\n")
        reason = self._stop()
        self.assertIn("in there (prefix=THERE", reason)
        self.assertIn(self.there.as_posix(), reason)
        self.assertIn("src/new.py:1", reason)
        self.assertNotIn("old.py", reason)

    def test_every_edited_project_is_named(self) -> None:
        self._edit(self.here / "a.py", "print(err)\n")
        self._edit(self.there / "b.py", "print(err)\n")
        reason = self._stop()
        self.assertIn("in here (prefix=HERE", reason)
        self.assertIn("in there (prefix=THERE", reason)

    def test_a_clean_project_does_not_clear_the_others(self) -> None:
        self._edit(self.here / "a.py", "x = 1\n")
        self._edit(self.there / "b.py", "print(err)\n")
        self.assertNotIn("in here", self._stop())
        self.assertTrue(self._dirty())
        self.assertEqual(1, len(ambient.load_session_state("s")["edited_files"]))
        self._edit(self.there / "b.py", "x = 1\n")
        self.assertEqual("", self._stop())
        self.assertFalse(self._dirty())

    def test_a_cli_gate_clears_only_its_own_project(self) -> None:
        self._edit(self.here / "a.py", "x = 1\n")
        self._edit(self.there / "b.py", "print(err)\n")
        self.assertTrue(ambient.gate(self.here, session_id="s")["ok"])
        self.assertTrue(self._dirty())
        self.assertFalse(ambient.gate(self.there, session_id="s")["ok"])

    def test_the_folder_of_the_session_need_not_be_a_project(self) -> None:
        plain = self.tmp / "plain"
        plain.mkdir()
        self._edit(self.there / "b.py", "print(err)\n")
        self.assertIn("in there", self._stop(plain))

    def test_a_subfolder_as_cwd_still_means_its_project(self) -> None:
        self._edit(self.here / "sub" / "a.py", "print(err)\n")
        self.assertIn("sub/a.py:1", self._stop(self.here / "sub"))
        self.assertFalse((self.here / "sub" / ".error_contract").exists())

    def test_a_nested_project_with_its_own_baseline_is_its_own_project(self) -> None:
        nested = self._project("here/module")
        self._edit(nested / "a.py", "print(err)\n")
        self.assertIn("in module (", self._stop())

    def test_exempt_and_unknown_projects_are_skipped(self) -> None:
        exempt = self._project("here/tool", baseline=False, extra="[tool.error-contract]\nexempt = true\n")
        unknown = self._project("unknown", baseline=False)
        self._edit(exempt / "a.py", "print(err)\n")
        self._edit(unknown / "a.py", "print(err)\n")
        self.assertEqual("", self._stop())
        self.assertFalse(self._dirty())
        self.assertFalse((unknown / ".error_contract").exists())  # no state in folders nobody registered

    def test_a_missing_baseline_never_absorbs_the_edit(self) -> None:
        ambient.baseline_path(self.there).unlink()
        self._edit(self.there / "b.py", "print(err)\n")
        reason = self._stop(self.there)
        self.assertIn("b.py:1", reason)
        self.assertNotIn("old.py", reason)

    def test_one_broken_project_does_not_hide_the_other(self) -> None:
        self._edit(self.here / "a.py", "x = 1\n")
        self._edit(self.there / "b.py", "print(err)\n")
        real = hooks_runner.gate

        def gate(root, **kw):
            if Path(root).name == "here":
                raise RuntimeError("boom")
            return real(root, **kw)

        with mock.patch.object(hooks_runner, "gate", side_effect=gate):
            reason = self._stop()
            self.assertIn("could not run in here (RuntimeError)", reason)
            self.assertIn("b.py:1", reason)
            self.assertNotIn("could not run", self._stop(stop_hook_active=True))
        self.assertTrue(self._dirty())

    def test_an_mcp_tool_without_a_file_is_no_edit(self) -> None:
        self._tool("mcp__claude-artifacts__edit_version", {"slug": "x", "edits": []})
        self.assertFalse(self._dirty())
        self.assertEqual("", self._stop())

    def test_an_edit_tool_without_its_path_checks_the_whole_project(self) -> None:
        self._edit(self.there / "b.py", "x = 1\n")
        self._tool("Edit", {})
        reason = self._stop(self.there)
        self.assertIn("in here (prefix=HERE, checked: all files)", reason)
        self.assertNotIn("in there", reason)

    def test_edit_tools_of_every_harness_are_recorded(self) -> None:
        for tool, key in (("NotebookEdit", "notebook_path"), ("write_to_file", "TargetFile"),
                          ("replace_file_content", "TargetFile"), ("mcp__fs__write_file", "path")):
            with self.subTest(tool):
                (self.here / "a.py").write_text("print(err)\n", encoding="utf-8")
                self._tool(tool, {key: str(self.here / "a.py")})
                self.assertIn("a.py:1", self._stop())
                ambient.save_session_state({"session_id": "s", "edited_files": []}, "s")

    def test_reading_a_file_is_no_edit(self) -> None:
        self._tool("view_file", {"AbsolutePath": str(self.here / "old.py")})
        self.assertFalse(self._dirty())


class ForcedGate(unittest.TestCase):
    """`error-contract gate . --force` runs without a session, so it must not trust a stored one."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "proj"
        self.root.mkdir()
        (self.root / "pyproject.toml").write_text("[project]\nname='p'\n", encoding="utf-8")
        (self.root / "old.py").write_text("print(err)\n", encoding="utf-8")
        ambient._write_baseline(self.root, "DEMO", [])
        patches = [mock.patch.object(Path, "home", return_value=Path(self.tmp.name) / "home"),
                   mock.patch.dict(os.environ, {"GROK_SESSION_ID": ""})]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        # What the shared "default" session looks like in practice: files of other projects,
        # up to 1.7.0 also as relative paths that fit any project.
        self._store(str(Path(self.tmp.name) / "other" / "x.py"), "tests/test_economy.py")

    def _store(self, *files: str) -> None:
        state = {**ambient.load_session_state(), "dirty": True, "edited_files": list(files)}
        ambient.save_session_state(state)
        self.before = ambient.session_state_path().read_text(encoding="utf-8")

    def _gate(self, *flags: str) -> tuple[int, str]:
        out = io.StringIO()
        with redirect_stdout(out):
            code = cli.main(["gate", str(self.root), *flags])
        return code, out.getvalue()

    def _git(self, *args: str) -> None:
        subprocess.run(["git", "-C", str(self.root), "-c", "user.name=t", "-c", "user.email=t@example.com",
                        "-c", "commit.gpgsign=false", *args], check=True, capture_output=True, timeout=60)

    def test_without_git_it_checks_all_files_and_says_so(self) -> None:
        code, text = self._gate("--force")
        self.assertEqual(1, code)
        self.assertIn("old.py:1", text)
        self.assertIn("checked: all files", text)

    def test_with_git_it_checks_the_changes_and_says_so(self) -> None:
        self._git("init", "-q")
        self._git("add", "old.py", "pyproject.toml")
        self._git("commit", "-qm", "x")
        (self.root / "new.py").write_text("x = 1\n", encoding="utf-8")
        code, text = self._gate("--force")
        self.assertEqual(0, code, text)
        self.assertIn("checked: 1 changed file(s) from git", text)
        (self.root / "new.py").write_text("print(err)\n", encoding="utf-8")
        code, text = self._gate("--force")
        self.assertEqual(1, code)
        self.assertIn("new.py:1", text)
        self.assertNotIn("old.py", text)
        self.assertEqual(1, self._gate("--force", "--all-files")[1].count("old.py:1"))

    def test_with_a_clean_git_tree_it_checks_all_files(self) -> None:
        self._git("init", "-q")
        self._git("add", "old.py", "pyproject.toml")  # .error_contract/ stays untracked
        self._git("commit", "-qm", "x")
        code, text = self._gate("--force")
        self.assertEqual(1, code)
        self.assertIn("checked: all files", text)

    def test_a_named_file_is_the_only_one_checked(self) -> None:
        self.assertEqual(1, self._gate("--force", "--file", "old.py")[0])
        self.assertEqual(0, self._gate("--force", "--file", "pyproject.toml")[0])
        for missing in (str(Path(self.tmp.name) / "other" / "x.py"), "typo.py"):
            code, text = self._gate("--force", "--file", missing)
            self.assertEqual(1, code)
            self.assertIn("nothing checked", text)

    def test_without_a_baseline_nothing_is_absorbed(self) -> None:
        ambient.baseline_path(self.root).unlink()
        code, text = self._gate("--force")
        self.assertEqual(1, code)
        self.assertIn("old.py:1", text)
        self.assertFalse(ambient.baseline_path(self.root).is_file())

    def test_the_stored_session_is_left_alone(self) -> None:
        self._gate("--force", "--file", "old.py")
        self.assertEqual(self.before, ambient.session_state_path().read_text(encoding="utf-8"))

    def test_without_force_foreign_edits_are_a_skip_not_an_ok(self) -> None:
        self._store(str(Path(self.tmp.name) / "other" / "x.py"))
        code, text = self._gate()
        self.assertEqual(0, code)
        self.assertIn("skip (no_edits_in_this_project)", text)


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
