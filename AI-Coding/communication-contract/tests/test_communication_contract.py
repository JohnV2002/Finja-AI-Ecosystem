"""
======================================================================
                        Communication Contract
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  tests / test_communication_contract.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 0.7.0
  Description: Tests for the engine: scanner rules, contract validation,
               schema strictness, plan/gate CLI and skill install.

  New in v0.6.0:
    - endpoint control: listen, ports, endpoint_env, compose scan
  New in v0.2.0:
    - First engine test suite

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License.

======================================================================
"""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "runtime" / "python"))

from communication_contract.cli import main  # noqa: E402
from communication_contract.contract import build_contract, validate_contract, write_contract  # noqa: E402
from communication_contract.install_skills import install_skills  # noqa: E402
from communication_contract.scanner import scan_project  # noqa: E402
from communication_contract.schema_lint import SUPPORTED, lint_schema  # noqa: E402

SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "additionalProperties": False,
    "required": ["player"],
    "properties": {"player": {"type": "string", "maxLength": 16}},
}


def write(root: Path, rel: str, text: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def run_cli(*args: str) -> tuple[int, str]:
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        code = main(list(args))
    return code, buffer.getvalue()


def rules_in(tmp: str) -> list[str]:
    return [finding.rule for finding in scan_project(tmp)]


class Scanner(unittest.TestCase):
    def test_unauthenticated_route_file_is_high(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            write(Path(tmp), "api.py", "from fastapi import FastAPI\napp = FastAPI()\n\n@app.post('/ban')\n"
                                       "async def ban(payload: dict):\n    return payload\n")
            self.assertEqual(["CM-AUTH-001", "CM-SCHEMA-001"], rules_in(tmp))

    def test_route_file_with_jcomm_is_fine(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            write(Path(tmp), "api.py", "from jcomm import Receiver\n@app.post('/ban')\nasync def ban(request):\n"
                                       "    accepted = receiver.check(...)\n")
            self.assertEqual([], rules_in(tmp))

    def test_fail_open_auth(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            write(Path(tmp), "auth.py", "def check(expected, supplied):\n    if expected is None:\n        return\n"
                                        "    compare(expected, supplied)\n")
            self.assertEqual(["CM-AUTH-003"], rules_in(tmp))
            write(Path(tmp), "auth.py", "def check(expected, supplied):\n    if expected is None:\n"
                                        "        raise RuntimeError('no key configured')\n")
            self.assertEqual([], rules_in(tmp))
            write(Path(tmp), "auth.py", "def lookup(keys, name):\n    key = keys.get(name)\n    if key is None:\n"
                                        "        return None\n    return key\n")
            self.assertEqual([], rules_in(tmp))

    def test_identity_headers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            write(Path(tmp), "a.py", "who = request.headers.get('X-Flare-Approver-Id')\n")
            write(Path(tmp), "b.py", "async def x(x_caller_service: str | None = Header(default=None)):\n    pass\n")
            write(Path(tmp), "C.java", "String user = exchange.getRequestHeaders().getFirst(\"x\");\n"
                                       "String id = request.getHeader(\"X-Player-Id\");\n")
            self.assertEqual(["CM-ID-001"] * 3, rules_in(tmp))

    def test_plain_http_and_bearer_service_calls(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            write(Path(tmp), "Api.java", 'var url = "http://192.0.2.10:8787/mc/v1";\n'
                                         '.header("Authorization", "Bearer " + settings.token())\n'
                                         'var local = "http://127.0.0.1:8787/";\n'
                                         'var ns = "http://www.w3.org/2000/svg";\n')
            self.assertEqual(["CM-SIG-001", "CM-TLS-001"], sorted(rules_in(tmp)))

    def test_jcomm_receiver_counts_as_schema_check(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            write(Path(tmp), "api.py", "from jcomm import Receiver, Refusal\n"
                                       "app.router.add_post('/mc/v1/link', self.link)\n"
                                       "async def link(self, request):\n    body = await request.json()\n")
            self.assertNotIn("CM-SCHEMA-001", rules_in(tmp))
            write(Path(tmp), "api.py", "app.router.add_post('/mc/v1/link', self.link)\n"
                                       "async def link(self, request):\n    body = await request.json()\n")
            self.assertIn("CM-SCHEMA-001", rules_in(tmp))

    def test_middleware_auth_and_test_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            write(Path(tmp), "api.py", "app = web.Application(middlewares=[self._guard])\n"
                                       "app.router.add_post('/mc/v1/link', self.link)\n\n@web.middleware\n"
                                       "async def _guard(self, request, handler):\n    ...\n")
            write(Path(tmp), "tests/test_api.py", "headers.get('X-Caller-Id')\n")
            write(Path(tmp), "src/test/java/ApiTest.java", 'var u = "http://192.0.2.1/";\n')
            write(Path(tmp), "test_probe.py", "headers.get('X-Caller-Id')\n")
            self.assertEqual([], rules_in(tmp))

    def test_inline_allow_needs_a_reason(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            write(Path(tmp), "a.js", "// communication-contract: allow CM-SIG-001 end-user Firebase token\n"
                                     "headers = {'Authorization': 'Bearer ' + idToken}\n"
                                     "headers2 = {'Authorization': 'Bearer ' + other} "
                                     "// communication-contract: allow CM-SIG-001\n")
            self.assertEqual(["CM-SIG-001"], rules_in(tmp))


COMPOSE = """services:
  bot:
    ports:
      - '127.0.0.1:8787:8787'
      - "9000:9000"
      # communication-contract: allow CM-PORT-001 metrics port, firewall limits it to the LAN
      - 9100:9100
      - 5432
    expose:
      - 8080
  web:
    ports: ["8443:443"]
  side:
    ports:
      - target: 7000
        published: 7000
"""


class ComposePorts(unittest.TestCase):
    def scan(self, listen: list | None, exempt: bool = False) -> list[tuple[str, int]]:
        with tempfile.TemporaryDirectory() as tmp:
            write(Path(tmp), "deploy/docker-compose.yml", COMPOSE)
            contract = {"exempt": True, "reason": "x"} if exempt else {"listen": listen}
            return [(f.rule, f.line) for f in scan_project(tmp, contract=contract)]

    def test_published_ports_against_listen(self) -> None:
        found = self.scan([{"port": 8787, "scope": "loopback"}, {"port": 9000, "scope": "loopback"},
                           {"port": 8443, "scope": "public"}, {"port": 7000, "scope": "container_network"}])
        self.assertEqual([("CM-PORT-001", 8), ("CM-PORT-002", 5), ("CM-PORT-002", 15)], sorted(found))

    def test_old_contract_without_listen_reports_every_published_port(self) -> None:
        self.assertEqual(5, len(self.scan(None)))

    def test_exempt_and_missing_contracts_are_not_checked(self) -> None:
        self.assertEqual([], self.scan(None, exempt=True))
        with tempfile.TemporaryDirectory() as tmp:
            write(Path(tmp), "compose.yaml", COMPOSE)
            self.assertEqual([], scan_project(tmp))

    def test_gate_checks_a_changed_compose_file(self) -> None:
        from communication_contract.scanner import scan_project as scan
        with tempfile.TemporaryDirectory() as tmp:
            write(Path(tmp), "compose.yaml", COMPOSE)
            found = scan(tmp, contract={"listen": []}, only=["compose.yaml"])
            self.assertTrue(found and all(f.rule == "CM-PORT-001" for f in found))


class Contract(unittest.TestCase):
    def valid(self, root: Path) -> dict:
        write(root, "schemas/join.json", json.dumps(SCHEMA))
        data = build_contract(root)
        data["service"] = "msr-bot"
        data["keys"]["bao_path"] = "comm/msr-bot"
        data["listen"] = [{"port": 8787, "scope": "loopback"}]
        data["serves"] = [{"action": "mc.join.check.v1", "method": "POST", "path": "/mc/v1/join",
                           "schema": "schemas/join.json", "max_bytes": 512, "callers": ["msr-velocity"],
                           "transport": "ssh_tunnel", "transport_reason": "home to ZAP via restricted key",
                           "state_changing": False}]
        data["calls"] = [{"service": "analytics", "action": "events.ingest.v1", "on_down": "fail_open",
                          "reason": "analytics is optional", "endpoint_env": "ANALYTICS_ENDPOINT"}]
        return data

    def save(self, root: Path, data: dict) -> list[str]:
        write(root, "communication_contract.json", json.dumps(data))
        return validate_contract(root)

    def test_init_then_declared_links_validate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target, written = write_contract(tmp)
            self.assertTrue(written)
            self.assertEqual([], validate_contract(tmp))
            code, out = run_cli("plan", tmp)
            self.assertIn("CM-LINK-001", out)
            self.assertEqual([], self.save(Path(tmp), self.valid(Path(tmp))))

    def test_contract_problems_are_reported(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = self.valid(root)
            entry = data["serves"][0]
            entry.update(action="JoinCheck", max_bytes=5_000_000, callers=["msr-bot", "msr-bot"],
                         transport="ssh_tunnel", transport_reason="")
            data["serves"].append(dict(entry, path="/mc/v1/join"))
            data["calls"][0].update(on_down="fail_open", reason="")
            data["exceptions"] = [{"rule": "CM-NOPE-001", "path": "x"}]
            data["replay_window_seconds"] = 3600
            problems = " | ".join(self.save(root, data))
            for needle in ("area.verb.v1", "max_bytes must be", "lists a service twice", "service itself",
                           "transport_reason", "declared twice", "reason is required for fail_open",
                           "known CM rule", "replay_window_seconds"):
                self.assertIn(needle, problems)

    def test_post_without_body_limit_and_missing_schema(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = self.valid(root)
            data["serves"][0]["max_bytes"] = 0
            self.assertTrue(any("carry a body" in p for p in self.save(root, data)))
            data["serves"][0].update(max_bytes=100, schema="schemas/missing.json")
            self.assertTrue(any("not found" in p for p in self.save(root, data)))
            data["serves"][0]["schema"] = "../outside.json"
            self.assertTrue(any("inside the project" in p for p in self.save(root, data)))

    def test_openbao_keys_name_the_receiver_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = self.valid(root)
            data["keys"]["bao_path"] = "comm/other"
            self.assertTrue(any("comm/msr-bot" in p for p in self.save(root, data)))
            data["keys"] = {"provider": "env-transitional", "env_prefix": "JCOMM_KEY_", "bao_path": "comm/msr-bot"}
            self.assertTrue(any("only belongs to provider openbao" in p for p in self.save(root, data)))
            del data["keys"]["bao_path"]
            self.assertEqual([], self.save(root, data))
            code, out = run_cli("plan", tmp)
            self.assertIn("comm-keys.sh", out)

    def test_endpoint_control(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = self.valid(root)
            data["listen"] = [{"port": 8787, "scope": "public"}, {"port": 8787, "scope": "loopback"},
                              {"port": 70000, "scope": "loopback"}, {"port": 9000, "scope": "moon"},
                              {"port": 8788, "scope": "loopback"}]
            data["calls"][0]["endpoint_env"] = "https://leak.example"
            problems = " | ".join(self.save(root, data))
            for needle in ("reason is required for scope public", "declared twice", "port must be 1..65535",
                           "scope must be one of", "port is required when listen", "CM-ENDPOINT-001"):
                self.assertIn(needle, problems)
            self.assertNotIn("leak.example", problems)
            data = self.valid(root)
            data["listen"] = [{"port": 8787, "scope": "lan", "reason": "LAN dashboard"}]
            self.assertTrue(any("needs a loopback listener" in p for p in self.save(root, data)))
            data["serves"][0]["port"] = 9999
            self.assertTrue(any("not declared in listen" in p for p in self.save(root, data)))
            data = self.valid(root)
            data["listen"] = []
            self.assertTrue(any("CM-PORT-003" in p for p in self.save(root, data)))

    def test_exempt_contract(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            write(Path(tmp), "communication_contract.json", json.dumps({"exempt": True, "reason": "CLI only"}))
            self.assertEqual([], validate_contract(tmp))
            _code, out = run_cli("plan", tmp)
            self.assertIn("skip", out)


class SchemaLint(unittest.TestCase):
    def test_strict_schema_passes(self) -> None:
        self.assertEqual([], lint_schema(SCHEMA))

    def test_loose_schemas_are_reported(self) -> None:
        loose = {"$schema": "https://json-schema.org/draft/2020-12/schema", "type": "object",
                 "required": ["missing"],
                 "properties": {"name": {"type": "string"}, "tags": {"type": "array"},
                                "any": {"oneOf": []}, "meta": {"type": "object", "additionalProperties": {
                                    "type": "string", "maxLength": 5}}}}
        problems = " | ".join(lint_schema(loose))
        for needle in ("additionalProperties: false", "strings need maxLength", "arrays need maxItems",
                       "arrays need items", "cannot enforce: oneOf", "needs a type", "'missing' is not in",
                       "plus maxProperties"):
            self.assertIn(needle, problems)
        self.assertTrue(lint_schema({"type": "object"}))  # no $schema

    def test_keyword_set_matches_the_runtime(self) -> None:
        from jcomm.schema import SUPPORTED as RUNTIME
        self.assertEqual(RUNTIME, SUPPORTED)


class Cli(unittest.TestCase):
    def test_gate_blocks_high_findings_and_broken_contract(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            write(Path(tmp), "x.py", "headers.get('X-Caller-Id')\n")
            code, out = run_cli("gate", tmp, "--all")
            self.assertEqual(1, code)
            self.assertIn("CM-ID-001", out)
        with tempfile.TemporaryDirectory() as tmp:
            write(Path(tmp), "communication_contract.json", json.dumps({"schema_version": "1.0"}))
            code, out = run_cli("gate", tmp, "--all")
            self.assertEqual(1, code)
            self.assertIn("contract problem", out)

    def test_gate_ok_and_detect(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            write(Path(tmp), "x.py", "import httpx\nclient = httpx.AsyncClient()\n")
            code, out = run_cli("gate", tmp, "--all")
            self.assertEqual(0, code)
            code, out = run_cli("detect", tmp)
            self.assertIn("httpx", out)

    def test_install_antigravity_plugin_and_skip_missing_apps(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home, appdata = Path(tmp) / "home", Path(tmp) / "appdata"
            (home / ".gemini").mkdir(parents=True)
            result = install_skills(home, engines=("antigravity", "kimi"), appdata=appdata, skip_missing=True)
            self.assertEqual(["kimi"], result["skipped"])
            plugin = home / ".gemini" / "config" / "plugins" / "communication-contract"
            self.assertTrue((plugin / "skills" / "communication-contract" / "SKILL.md").is_file())
            self.assertTrue((plugin / "rules" / "AGENTS.md").read_text(encoding="utf-8").strip())
            self.assertTrue((plugin / "plugin.json").is_file())

    def test_install_skills_into_a_fake_home(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            result = install_skills(home=home, engines=("claude", "codex"))
            self.assertTrue((home / ".claude" / "skills" / "communication-contract" / "SKILL.md").is_file())
            text = (home / ".claude" / "CLAUDE.md").read_text(encoding="utf-8")
            self.assertIn("COMMUNICATION_CONTRACT_BEGIN", text)
            self.assertEqual("added", result["globals"]["codex"])
            self.assertEqual("updated", install_skills(home=home, engines=("claude",))["globals"]["claude"])


if __name__ == "__main__":
    unittest.main()
