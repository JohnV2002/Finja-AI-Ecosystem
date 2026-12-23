"""
======================================================================
                        Communication Contract
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  tests / test_languages_hooks.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 0.8.0
  Description: Rules for Java, Kotlin, C#, Go and PHP, false positives from real projects,
               vendored jcomm drift and the agent hooks.

  New in v0.7.0:
    - First version (Phase 6 inspection gaps)

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License.

======================================================================
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from communication_contract import hooks_runner
from communication_contract.drift import RUNTIME_JAVA, RUNTIME_PY, _code, drift_findings
from communication_contract.install_skills import install_skills, merge_hooks
from communication_contract.scanner import scan_project

# (file, text, line, rule): each file is scanned alone because some rules look at the whole file.
BAD = [
    ("Orders.java", '@RestController\nclass O {\n  @PostMapping("/v1/orders")\n  String c() { return ""; }\n}', 3,
     "CM-AUTH-001"),
    ("Orders2.java", '@Path("/v1")\nclass O {\n  @DELETE\n  public void d() {}\n}', 3, "CM-AUTH-001"),
    ("Grant.kt", 'routing {\n  post("/v1/grant") {\n    call.respond("ok")\n  }\n}', 2, "CM-AUTH-001"),
    ("Api.cs", 'app.MapPost("/v1/orders", (Order o) => Results.Ok());', 1, "CM-AUTH-001"),
    ("Ctl.cs", 'class C : ControllerBase {\n  [HttpDelete("{id}")]\n  public IActionResult D(int id) => Ok();\n}', 2,
     "CM-AUTH-001"),
    ("main.go", 'func main() {\n\thttp.HandleFunc("/v1/orders", create)\n}', 2, "CM-AUTH-001"),
    ("gin.go", 'r := gin.Default()\nr.POST("/v1/orders", create)', 2, "CM-AUTH-001"),
    ("api.php", "<?php\nRoute::post('/v1/orders', [C::class, 'store']);", 2, "CM-AUTH-001"),
    ("raw.php", '<?php\nif ($_SERVER["REQUEST_METHOD"] === "POST") {\n}', 2, "CM-AUTH-001"),
    ("open.py", 'def ok(h):\n    if not settings.api_token:  # dev mode\n        return True\n    return h', 2,
     "CM-AUTH-003"),
    ("open1.py", "def ok(h):\n    if not token: return True\n    return h == token", 2, "CM-AUTH-003"),
    ("open.js", "function a(req, res, next) {\n  if (!process.env.API_TOKEN) return next();\n}", 2, "CM-AUTH-003"),
    ("Open.java", "boolean ok(String h) {\n  if (token == null || token.isEmpty()) return true;\n}", 2, "CM-AUTH-003"),
    ("Open.kt", "fun ok(h: String?): Boolean {\n  if (apiToken.isNullOrBlank()) return true\n}", 2, "CM-AUTH-003"),
    ("Open.cs", "bool Ok(string h) {\n  if (string.IsNullOrEmpty(_token)) return true;\n}", 2, "CM-AUTH-003"),
    ("open.go", 'func ok(h string) bool {\n\tif secretKey == "" { return true }\n}', 2, "CM-AUTH-003"),
    ("open.php", "<?php\nfunction ok($h) {\n  if (empty($apiKey)) { return true; }\n}", 3, "CM-AUTH-003"),
    ("id.java", 'String c = request.getHeader("X-Caller");', 1, "CM-ID-001"),
    ("id.go", 'caller := r.Header.Get("X-Service")', 1, "CM-ID-001"),
    ("id.php", "<?php\n$u = $_SERVER['HTTP_X_USER_ID'];", 2, "CM-ID-001"),
    ("id.cs", 'var a = Request.Headers["X-Actor"];', 1, "CM-ID-001"),
    ("body.py", 'payload = await request.json()\nsvc = payload.get("source_service")', 2, "CM-ID-001"),
    ("body.js", "const who = req.body.callerId;", 1, "CM-ID-001"),
    ("b.js", "const h = { Authorization: `Bearer ${process.env.BOT_TOKEN}` };", 1, "CM-SIG-001"),
    ("b.kt", 'header(HttpHeaders.Authorization, "Bearer $token")', 1, "CM-SIG-001"),
    ("b.cs", 'c.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Bearer", t);', 1, "CM-SIG-001"),
    ("b.go", 'req.Header.Set("Authorization", "Bearer "+token)', 1, "CM-SIG-001"),
    ("b.php", '<?php\n$h = ["Authorization: Bearer " . $token];', 2, "CM-SIG-001"),
    ("k.py", 'requests.post(url, headers={"X-Api-Key": API_KEY}, json=d)', 1, "CM-SIG-001"),
    ("in.php", '<?php\n$d = json_decode(file_get_contents("php://input"), true);', 2, "CM-SCHEMA-001"),
]
GOOD = [
    ("Sec.java", '@RestController\nclass G {\n  @PreAuthorize("hasRole(\'S\')")\n  @PostMapping("/v1/g")\n  void g() {}\n}'),
    ("Auth.kt", 'routing {\n  authenticate("jcomm") {\n    post("/v1/grant") { }\n  }\n}'),
    ("a.go", 'r := gin.Default()\nr.Use(authMiddleware())\nr.POST("/v1/orders", create)'),
    ("a.cs", 'app.MapPost("/v1/orders", Create).RequireAuthorization();'),
    ("a.php", "<?php\nRoute::post('/v1/o', [C::class, 's'])->middleware('auth:api');"),
    ("g.java", '@GetMapping("/v1/status")\npublic String s() { return "ok"; }'),
    ("closed.js", 'function a(req, res, next) {\n  if (!process.env.API_TOKEN) throw new Error("missing");\n}'),
    ("trace.js", 'const t = req.headers["x-trace-id"];'),
    ("corr.py", 'cid = request.headers.get("X-Correlation-Id")'),
    ("rid.py", 'rid = request.headers.get("X-Request-Id")'),
    ("read.py", 'given = request.headers.get("X-Api-Key")'),
    ("zod.js", 'app.post("/v1/x", requireAuth, (req, res) => {\n  const data = Order.parse(req.body);\n});'),
    # found on real projects during the Phase 6 inspection
    ("session.py", ('@app.post("/api/meetings")\nasync def m(request):\n    user = _session_user(request)\n'
                   '    if user is None:\n        return JSONResponse({"error": "x"}, status_code=401)')),
    ("config.py", 'data = json.loads(path.read_text())\nservice = data.get("service")'),
    ("anim.py", "def play(new_key):\n    if not new_key: return\n    show(new_key)"),
]


def write(root: Path, rel: str, text: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text + "\n", encoding="utf-8")
    return path


class Languages(unittest.TestCase):
    def test_each_sample_fires_its_rule(self) -> None:
        for name, text, line, rule in BAD:
            with self.subTest(file=name), tempfile.TemporaryDirectory() as tmp:
                write(Path(tmp), name, text)
                found = {(f.rule, f.line) for f in scan_project(tmp)}
                self.assertIn((rule, line), found)

    def test_safe_samples_stay_quiet(self) -> None:
        for name, text in GOOD:
            with self.subTest(file=name), tempfile.TemporaryDirectory() as tmp:
                write(Path(tmp), name, text)
                self.assertEqual([], [(f.rule, f.line) for f in scan_project(tmp)])


class Drift(unittest.TestCase):
    def vendor(self, root: Path) -> Path:
        target = root / "app" / "jcomm"
        shutil.copytree(RUNTIME_PY, target, ignore=shutil.ignore_patterns("__pycache__"))
        return target

    def test_exact_copy_with_own_header_is_clean(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = self.vendor(Path(tmp))
            signatures = target / "signatures.py"
            text = signatures.read_text(encoding="utf-8")
            body = text[text.index('"""', 3) + 3:]
            signatures.write_text('"""\nProject: MSR Bot\nVersion: 2.45.0\n"""' + body, encoding="utf-8")
            java = Path(tmp) / "src" / "JcommSigner.java"
            java.parent.mkdir()
            java.write_text("// my header\n" + RUNTIME_JAVA.read_text(encoding="utf-8")[
                RUNTIME_JAVA.read_text(encoding="utf-8").index("package "):], encoding="utf-8")
            self.assertEqual([], drift_findings(tmp))

    def test_changed_and_missing_files_block(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = self.vendor(Path(tmp))
            (target / "observe.py").unlink()
            schema = target / "schema.py"
            schema.write_text(schema.read_text(encoding="utf-8").replace("MAX_DEPTH = 32", "MAX_DEPTH = 99"),
                              encoding="utf-8")
            found = {(f.path, f.snippet, f.severity) for f in scan_project(tmp, only=[])}
            self.assertEqual({("app/jcomm/observe.py", "missing observe.py", "high"),
                              ("app/jcomm/schema.py", "schema.py differs", "high")}, found)


class Hooks(unittest.TestCase):
    def run_hook(self, name: str, event: dict) -> dict | None:
        out = io.StringIO()
        with mock.patch("sys.stdin", io.StringIO(json.dumps(event))), contextlib.redirect_stdout(out):
            self.assertEqual(0, hooks_runner.main([name]))
        return json.loads(out.getvalue()) if out.getvalue() else None

    def test_edit_then_stop_blocks_until_fixed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as home, \
                mock.patch.dict(os.environ, {"COMMUNICATION_CONTRACT_HOME": home}):
            root = Path(tmp)
            target = write(root, "app/auth.py", "def ok(h):\n    if not token: return True\n    return h == token")
            write(root, "old.py", 'caller = request.headers.get("X-Service-Id")')  # not edited: never blocks
            base = {"session_id": "c1", "cwd": str(root)}
            self.run_hook("post_tool_use", {**base, "tool_name": "Write", "tool_input": {"file_path": str(target)}})
            answer = self.run_hook("stop", base)
            self.assertEqual("block", answer["decision"])
            self.assertIn("app/auth.py:2", answer["reason"])
            self.assertNotIn("old.py", answer["reason"])
            target.write_text("def ok(h):\n    if not token:\n        raise RuntimeError('no token')\n",
                              encoding="utf-8")
            self.assertIsNone(self.run_hook("stop", base))

    def test_broken_contract_blocks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as home, \
                mock.patch.dict(os.environ, {"COMMUNICATION_CONTRACT_HOME": home}):
            contract = write(Path(tmp), "communication_contract.json", json.dumps({"service": "svc-a"}))
            base = {"session_id": "c2", "cwd": tmp}
            self.run_hook("post_tool_use", {**base, "tool_input": {"file_path": str(contract)}})
            self.assertIn("- contract:", self.run_hook("stop", base)["reason"])

    def test_merge_keeps_other_hooks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            settings = Path(tmp) / "settings.json"
            other = {"type": "command", "command": "python -m crypto_contract.hooks_runner stop"}
            settings.write_text(json.dumps({"hooks": {"Stop": [{"hooks": [other]}]}}), encoding="utf-8")
            merge_hooks(settings, "claude")
            merge_hooks(settings, "claude")
            commands = [h["command"] for g in json.loads(settings.read_text(encoding="utf-8"))["hooks"]["Stop"]
                        for h in g["hooks"]]
            self.assertEqual([other["command"], "python -m communication_contract.hooks_runner stop"], commands)


class VersionLine(unittest.TestCase):
    def test_a_pure_version_bump_is_no_drift(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            for name, value in (("a.py", "0.1.0"), ("b.py", "9.9.9")):
                (Path(tmp) / name).write_text(f'"""{name}"""\n__version__ = "{value}"\nX = 1\n', encoding="utf-8")
            (Path(tmp) / "c.py").write_text('"""c"""\n__version__ = "0.1.0"\nX = 2\n', encoding="utf-8")
            self.assertEqual(_code(Path(tmp) / "a.py"), _code(Path(tmp) / "b.py"))
            self.assertNotEqual(_code(Path(tmp) / "a.py"), _code(Path(tmp) / "c.py"))


class ZCode(unittest.TestCase):
    """ZCode (Z.ai) nests events under hooks.events and runs config hooks only with enabled=true."""

    def test_install_merges_into_the_app_config(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            config = home / ".zcode" / "cli" / "config.json"
            config.parent.mkdir(parents=True)
            other = {"type": "process", "command": "python", "args": ["-m", "error_contract.hooks_runner", "stop"]}
            config.write_text(json.dumps({"plugins": {"x": True}, "hooks": {"events": {"Stop": [{"hooks": [other]}]}}}),
                              encoding="utf-8")
            for _ in range(2):  # idempotent
                result = install_skills(home, engines=("zcode",))
            self.assertEqual("merged", result["hooks"]["zcode"])
            data = json.loads(config.read_text(encoding="utf-8"))
            self.assertEqual({"x": True}, data["plugins"])
            self.assertIs(True, data["hooks"]["enabled"])
            stop = [h["args"][1] for g in data["hooks"]["events"]["Stop"] for h in g["hooks"]]
            self.assertEqual(["error_contract.hooks_runner", "communication_contract.hooks_runner"], stop)
            self.assertTrue((home / ".zcode/skills/communication-contract/SKILL.md").is_file())
            self.assertIn("COMMUNICATION_CONTRACT_BEGIN", (home / ".zcode/AGENTS.md").read_text(encoding="utf-8"))

    def test_hooks_switched_off_by_the_user_stay_off(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp) / "config.json"
            config.write_text(json.dumps({"hooks": {"enabled": False}}), encoding="utf-8")
            self.assertIn("do not run", merge_hooks(config, "zcode"))
            self.assertIs(False, json.loads(config.read_text(encoding="utf-8"))["hooks"]["enabled"])

    def test_missing_app_is_skipped(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(["zcode"], install_skills(Path(tmp), engines=("zcode",), skip_missing=True)["skipped"])
            self.assertFalse((Path(tmp) / ".zcode").exists())

    def test_apply_patch_payload(self) -> None:
        event = {"tool_name": "ApplyPatch", "tool_input": {"patch_text": "*** Update File: a.py\n"},
                 "tool_response": {"files": [{"filePath": "b.py", "type": "add"}]}}
        self.assertEqual(["a.py", "b.py"], hooks_runner.edited_paths(event))


if __name__ == "__main__":
    unittest.main()
