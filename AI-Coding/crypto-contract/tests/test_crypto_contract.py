"""
======================================================================
                           Crypto Contract
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  tests / test_crypto_contract.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 0.8.0
  Description: Scanner, secrets audit, contract and CLI tests.

  New in v0.1.0:
    - Positive and negative samples per rule, redaction, exceptions, secrets verdicts

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License.

======================================================================
"""

from __future__ import annotations

import contextlib
import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from crypto_contract import cli
from crypto_contract.contract import build_contract, validate_contract, write_contract
from crypto_contract.install_skills import install_skills
from crypto_contract.scanner import scan_project
from crypto_contract.secrets_scan import assess, scan_secrets

# Each sample line must trigger exactly the named rule (fixtures are written to temp dirs).
BAD = {
    "CC-TLS-001": ["requests.get(url, verify=False)", "const agent = new https.Agent({ rejectUnauthorized: false })",
                   "ctx = ssl._create_unverified_context()", "curl -k https://example.org/api"],
    "CC-TLS-002": ["ctx = ssl.SSLContext(ssl.PROTOCOL_TLSv1)", "ssl_protocols TLSv1 TLSv1.1;"],
    "CC-CIPH-001": ["cipher = DES.new(key, DES.MODE_CBC)", "c = crypto.createCipheriv('des-ede3-cbc', k, iv)"],
    "CC-CIPH-002": ["cipher = AES.new(key, AES.MODE_ECB)", 'Cipher c = Cipher.getInstance("AES");'],
    "CC-CIPH-003": ['iv = b"0123456789abcdef"', "nonce = bytes(12)", "byte[] x = new IvParameterSpec(new byte[16]);"],
    "CC-CIPH-004": ["cipher = Cipher(algorithms.AES(k), modes.CBC(iv))"],
    "CC-HASH-002": ["sig = hashlib.md5(secret + body).hexdigest()", "token = hashlib.sha1(seed).hexdigest()"],
    "CC-HASH-001": ["etag = hashlib.md5(data).hexdigest()"],
    "CC-RAND-001": ["token = ''.join(random.choice(chars) for _ in range(32))", "const sessionId = Math.random()"],
    # Fixture secrets are assembled at runtime so no secret-shaped literal sits in this file.
    "CC-KEY-002": ["DB_PASS" + 'WORD = "Xk9!vQ2#mLp7"', "api" + '_key: "AbC123xyz987QwE"'],
    "CC-KEY-004": ['url = "' + "://".join(["postgres", "app:S3cr3tPw9" + "@db:5432/app"]) + '"'],
    "CC-JWT-001": ['jwt.decode(t, options={"verify_signature": False})', "jwt.decode(t, key, algorithms=['none'])"],
    "CC-PWD-001": ["stored = hashlib.sha256(password.encode()).hexdigest()"],
    "CC-PWD-002": ["dk = hashlib.pbkdf2_hmac('sha256', pw, salt, 1000)"],
    "CC-RSA-001": ["key = rsa.generate_private_key(public_exponent=65537, key_size=2048)"],
    "CC-PQ-001": ["priv = ec.generate_private_key(ec.SECP256R1())"],
    "CC-CMP-001": ["if signature == expected:"],
    "CC-LOG-001": ['logger.info(f"login with password {password}")', "console.log(`auth ${token}`)",
                   "print(api_key)"],
}
GOOD = [
    "requests.get(url, verify=True)",
    "etag = hashlib.md5(data, usedforsecurity=False).hexdigest()",
    "token = secrets.token_urlsafe(32)",
    "x = random.choice(enemies)",
    "nonce = os.urandom(12)",
    "DB_PASSWORD = os.environ['DB_PASSWORD']",
    'TOKEN_KEY = "access_token"',
    'password_field = "passwordInput"',
    'url = "' + "://".join(["postgres", "app:${DB_PASSWORD}" + "@db/app"]) + '"',
    "if hmac.compare_digest(signature, expected):",
    "if signature is None:",
    'logger.info("password reset requested")',
    "dk = hashlib.pbkdf2_hmac('sha256', pw, salt, 600000)",
    "cipher = AESGCM(key)",
    "ssl_protocols TLSv1.2 TLSv1.3;",
    "ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)",
]


def write(root: Path, rel: str, text: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def run_cli(*args: str) -> tuple[int, str]:
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        code = cli.main(list(args))
    return code, buffer.getvalue()


class Scanner(unittest.TestCase):
    def test_each_rule_fires_on_its_samples(self) -> None:
        for rule, samples in BAD.items():
            for index, sample in enumerate(samples):
                with self.subTest(rule=rule, sample=sample), tempfile.TemporaryDirectory() as tmp:
                    suffix = ".conf" if sample.startswith("ssl_protocols") else (
                        ".sh" if sample.startswith("curl") else ".py")
                    write(Path(tmp), f"sample{index}{suffix}", sample + "\n")
                    rules = {f.rule for f in scan_project(tmp)}
                    self.assertIn(rule, rules)

    def test_safe_lines_are_quiet(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            write(Path(tmp), "good.py", "\n".join(GOOD) + "\n")
            write(Path(tmp), "nginx.conf", "ssl_protocols TLSv1.2 TLSv1.3;\n")
            findings = scan_project(tmp)
            self.assertEqual([], [(f.rule, f.line) for f in findings])

    def test_private_key_and_provider_tokens_are_redacted(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pem = "-----BEGIN " + "PRIVATE KEY-----\nMIIEv...\n"
            token = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"
            write(Path(tmp), "key.pem", pem)
            write(Path(tmp), "cfg.py", f'GITHUB = "{token}"\n')
            findings = scan_project(tmp)
            self.assertEqual({"CC-KEY-001", "CC-KEY-003"}, {f.rule for f in findings})
            for finding in findings:
                self.assertEqual("[redacted]", finding.snippet)
                self.assertNotIn(token, json.dumps(finding.to_dict()))

    def test_inline_allow_needs_reason(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            write(Path(tmp), "a.py",
                  "requests.get(u, verify=False)  # crypto-contract: allow CC-TLS-001 local test stub\n")
            write(Path(tmp), "b.py", "requests.get(u, verify=False)  # crypto-contract: allow CC-TLS-001\n")
            write(Path(tmp), "c.py", "# crypto-contract: allow CC-TLS-001 talks to a device with a fixed cert\n"
                                     "requests.get(u, verify=False)\n")
            paths = {f.path for f in scan_project(tmp)}
            self.assertEqual({"b.py"}, paths)

    def test_contract_exceptions_and_excludes_need_reason(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            write(Path(tmp), "legacy/old.py", "requests.get(u, verify=False)\n")
            write(Path(tmp), "vendor_x/lib.py", "cipher = AES.new(k, AES.MODE_ECB)\n")
            contract = {"exceptions": [{"rule": "CC-TLS-001", "path": "legacy/*", "reason": "migrated in phase 3"}],
                        "scan_exclude": [{"path": "vendor_x", "reason": ""}]}
            rules = {f.rule for f in scan_project(tmp, contract=contract)}
            self.assertEqual({"CC-CIPH-002"}, rules)  # exclude without reason is ignored

    def test_skip_dirs_and_only_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            write(Path(tmp), "node_modules/x/index.js", "x = Math.random() // token\n")
            write(Path(tmp), "a.py", "requests.get(u, verify=False)\n")
            write(Path(tmp), "b.py", "requests.get(u, verify=False)\n")
            self.assertEqual({"a.py", "b.py"}, {f.path for f in scan_project(tmp)})
            self.assertEqual({"b.py"}, {f.path for f in scan_project(tmp, only=["b.py", "../outside.py"])})


class Secrets(unittest.TestCase):
    def test_assess_never_echoes_and_grades(self) -> None:
        cases = {
            "": "empty", "changeme": "placeholder", "<your-token>": "placeholder", "Dein_Secret": "placeholder",
            "Client_Secret": "placeholder", "My_Client_ID": "placeholder",
            "password123": "weak",
            "Sommer2024!": "weak", "Bello2024": "weak", "kurz": "weak", "aaaaaaaaaaaaaaaa": "weak",
            "q7R!x2pL9#vT4mZ8wK1s": "ok",
        }
        for value, verdict in cases.items():
            with self.subTest(verdict=verdict):
                got, reason = assess(value)
                self.assertEqual(verdict, got)
                if value:
                    self.assertNotIn(value, reason)

    def test_env_scan_reuse_and_redaction(self) -> None:
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            shared = "Zq8#Lm2!Rt6&Wp4$Xv9"
            write(Path(a), ".env", f"DB_PASSWORD={shared}\nAPI_TOKEN=password123\nPORT=8080\n"
                                   "DATABASE_URL=postgres://app:changeme@db/app\nSECRET_FILE=/run/secrets/x\n")
            write(Path(a), ".env.example", "DB_PASSWORD=changeme\n")
            write(Path(b), "prod.env", f"POSTGRES_PASSWORD='{shared}'  \n")
            write(Path(b), "docker-compose.yml", "services:\n  db:\n    environment:\n"
                                                 "      POSTGRES_PASSWORD: ${POSTGRES_PASSWORD}\n"
                                                 "      REDIS_PASSWORD: hallo123\n")
            findings = scan_secrets([a, b])
            verdicts = {(Path(f.path).name, f.name): f.verdict for f in findings if f.line}
            self.assertEqual("reused", verdicts[(".env", "DB_PASSWORD")])
            self.assertEqual("reused", verdicts[("prod.env", "POSTGRES_PASSWORD")])
            self.assertEqual("weak", verdicts[(".env", "API_TOKEN")])
            self.assertEqual("placeholder", verdicts[(".env", "DATABASE_URL (URL password)")])
            self.assertEqual("weak", verdicts[("docker-compose.yml", "REDIS_PASSWORD")])
            names = {f.name for f in findings}
            self.assertNotIn("PORT", names)
            self.assertNotIn("SECRET_FILE", names)
            dump = json.dumps([f.to_dict() for f in findings])
            for secret in (shared, "password123", "hallo123", "changeme"):
                self.assertNotIn(secret, dump)

    def test_hygiene_dockerignore(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            write(Path(tmp), "Dockerfile", "FROM python:3.13\nCOPY . /app\n")
            write(Path(tmp), ".env", "X=1\n")
            reasons = [f.reason for f in scan_secrets([tmp]) if f.verdict == "hygiene"]
            self.assertTrue(any(".dockerignore" in r for r in reasons))
            write(Path(tmp), ".dockerignore", ".env\n")
            reasons = [f.reason for f in scan_secrets([tmp]) if f.verdict == "hygiene"]
            self.assertFalse(any(".dockerignore" in r for r in reasons))

    def test_hygiene_uses_nearest_docker_context(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            write(Path(tmp), "svc/Dockerfile", "FROM python:3.13\n")
            write(Path(tmp), "svc/.dockerignore", "private/\n")
            write(Path(tmp), "svc/private/.env", "X=1\n")
            write(Path(tmp), "tool/.env", "X=1\n")  # no Dockerfile above it inside the project
            reasons = [f.path for f in scan_secrets([tmp]) if ".dockerignore" in f.reason]
            self.assertEqual([], reasons)

    def test_hygiene_git_tracked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            try:
                subprocess.run(["git", "init", "-q"], cwd=tmp, check=True, capture_output=True, timeout=30)
            except (OSError, subprocess.SubprocessError):
                self.skipTest("git not available")
            write(Path(tmp), ".env", "X=1\n")
            reasons = [f.reason for f in scan_secrets([tmp]) if f.verdict == "hygiene"]
            self.assertTrue(any("not covered by .gitignore" in r for r in reasons))
            subprocess.run(["git", "add", "-f", ".env"], cwd=tmp, check=True, capture_output=True, timeout=30)
            reasons = [f.reason for f in scan_secrets([tmp]) if f.verdict == "hygiene"]
            self.assertTrue(any("tracked by git" in r for r in reasons))


class Contract(unittest.TestCase):
    def test_init_requires_customer_decision(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            write(Path(tmp), "app.py", "import sqlite3\n")
            target, written = write_contract(tmp)
            self.assertTrue(written)
            problems = validate_contract(tmp)
            self.assertTrue(any("customer_data" in p for p in problems))
            data = json.loads(target.read_text(encoding="utf-8"))
            self.assertEqual("pq-hybrid-2026", data["profile"])
            self.assertEqual("sqlite", data["data"]["stores"][0]["name"])
            data["data"]["customer_data"] = True
            target.write_text(json.dumps(data), encoding="utf-8")
            self.assertEqual([], validate_contract(tmp))

    def test_validation_rejects_unreasoned_exceptions_and_bad_values(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data = build_contract(tmp)
            data["data"]["customer_data"] = True
            data["data"]["stores"] = [{"name": "crm", "kind": "external", "protection": "field_encryption"}]
            data["exceptions"] = [{"rule": "CC-NOPE-001", "path": "x"}]
            data["keys"]["rotation_days"] = 0
            write(Path(tmp), "crypto_contract.json", json.dumps(data))
            problems = " | ".join(validate_contract(tmp))
            for needle in ("processor_agreement", "reason is required", "known rule ID", "rotation_days"):
                self.assertIn(needle, problems)

    def test_lifecycle_is_required_for_customer_data_and_listed_until_decided(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            write(Path(tmp), "app.py", "import sqlite3\n")
            target, _ = write_contract(tmp)
            data = json.loads(target.read_text(encoding="utf-8"))
            self.assertEqual({"retention_days": None, "until": "", "erasure": "planned", "backup_days": None},
                             data["data"]["stores"][0]["lifecycle"])
            data["data"]["customer_data"] = True
            target.write_text(json.dumps(data), encoding="utf-8")
            self.assertEqual([], validate_contract(tmp))  # undecided is allowed, but it is an open item
            code, out = run_cli("plan", tmp)
            self.assertIn("Decide the lifecycle of data store 'sqlite'", out)
            for part in ("retention_days or until", "erasure", "backup_days"):
                self.assertIn(part, out)
            data["data"]["stores"][0]["lifecycle"] = {"until": "account_deleted", "erasure": "command",
                                                      "backup_days": 14}
            target.write_text(json.dumps(data), encoding="utf-8")
            code, out = run_cli("plan", tmp)
            self.assertNotIn("Decide the lifecycle", out)
            del data["data"]["stores"][0]["lifecycle"]
            target.write_text(json.dumps(data), encoding="utf-8")
            self.assertTrue(any("lifecycle is required" in p for p in validate_contract(tmp)))

    def test_lifecycle_values_are_checked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data = build_contract(tmp)
            data["data"]["customer_data"] = False
            data["data"]["stores"] = [{"name": "db", "kind": "database", "protection": "none_needed",
                                       "lifecycle": {"retention_days": 0, "until": "forever", "erasure": "maybe",
                                                     "backup_days": -1}},
                                      {"name": "cache", "kind": "file", "protection": "none_needed",
                                       "lifecycle": {"retention_days": 30, "until": "account_deleted"}},
                                      {"name": "logs", "kind": "file", "protection": "none_needed"}]
            write(Path(tmp), "crypto_contract.json", json.dumps(data))
            problems = " | ".join(validate_contract(tmp))
            for needle in ("retention_days must be", "until must be", "erasure must be", "backup_days must be",
                           "not both"):
                self.assertIn(needle, problems)
            self.assertNotIn("stores[2].lifecycle", problems)  # no customer data: optional

    def test_exempt_contract(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            write(Path(tmp), "crypto_contract.json", json.dumps({"exempt": True, "reason": "static site"}))
            self.assertEqual([], validate_contract(tmp))
            code, out = run_cli("plan", tmp)
            self.assertEqual(0, code)
            self.assertIn("skip", out)


class Cli(unittest.TestCase):
    def test_scan_exit_codes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            write(Path(tmp), "a.py", "etag = hashlib.md5(data).hexdigest()\n")
            self.assertEqual(0, run_cli("scan", tmp)[0])  # medium only
            write(Path(tmp), "b.py", "requests.get(u, verify=False)\n")
            code, out = run_cli("scan", tmp)
            self.assertEqual(1, code)
            self.assertIn("CC-TLS-001", out)

    def test_secrets_cli_hides_values(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            write(Path(tmp), ".env", "ADMIN_PASSWORD=Sommer2024!\n")
            code, out = run_cli("secrets", tmp)
            self.assertEqual(1, code)
            self.assertIn("ADMIN_PASSWORD", out)
            self.assertNotIn("Sommer2024!", out)

    def test_gate_all_and_preflight(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            write(Path(tmp), "a.py", "import hashlib\n")
            self.assertEqual(0, run_cli("gate", tmp, "--all")[0])
            code, out = run_cli("preflight", tmp)
            self.assertEqual(0, code)
            self.assertIn("UNDECIDED", out)
            self.assertTrue((Path(tmp) / ".crypto_contract" / "ACTIVE.md").is_file())

    def test_install_skills_into_fake_home(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            write(home, ".claude/CLAUDE.md", "# existing\n")
            result = install_skills(home)
            self.assertEqual("added", result["globals"]["claude"])
            self.assertEqual("updated", install_skills(home)["globals"]["claude"])
            text = (home / ".claude" / "CLAUDE.md").read_text(encoding="utf-8")
            self.assertEqual(1, text.count("CRYPTO_CONTRACT_BEGIN"))
            self.assertTrue(text.startswith("# existing"))
            self.assertTrue((home / ".claude" / "skills" / "crypto-contract" / "SKILL.md").is_file())

    def test_install_antigravity_plugin_and_skip_missing_apps(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home, appdata = Path(tmp) / "home", Path(tmp) / "appdata"
            (home / ".gemini").mkdir(parents=True)
            result = install_skills(home, engines=("antigravity", "kimi"), appdata=appdata, skip_missing=True)
            self.assertEqual(["kimi"], result["skipped"])
            plugin = home / ".gemini" / "config" / "plugins" / "crypto-contract"
            self.assertTrue((plugin / "skills" / "crypto-contract" / "SKILL.md").is_file())
            self.assertTrue((plugin / "rules" / "AGENTS.md").read_text(encoding="utf-8").strip())
            self.assertTrue((plugin / "plugin.json").is_file())

    def test_install_selected_engines_including_kimi(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home, appdata = Path(tmp) / "home", Path(tmp) / "appdata"
            result = install_skills(home, engines=("claude", "kimi"), appdata=appdata)
            self.assertEqual({"claude", "kimi"}, set(result["globals"]))
            self.assertTrue((appdata / "kimi-desktop/daimon-share/daimon/skills/crypto-contract/SKILL.md").is_file())
            self.assertFalse((home / ".codex").exists())
            with self.assertRaises(ValueError):
                install_skills(home, engines=("nope",))


if __name__ == "__main__":
    unittest.main()
