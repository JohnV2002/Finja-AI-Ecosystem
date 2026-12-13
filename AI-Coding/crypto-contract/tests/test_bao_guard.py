"""
======================================================================
                           Crypto Contract
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  tests / test_bao_guard.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 0.3.0
  Description: Tests for the read-only OpenBao guard (synthetic data only).

  New in v0.3.0:
    - Policy parser, isolation and privilege rules, AppRole rules,
      advisory version matching, baseline drift, file locations confined to home

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License.

======================================================================
"""

from __future__ import annotations

import importlib.util
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

_SPEC = importlib.util.spec_from_file_location(
    "bao_guard", Path(__file__).resolve().parents[1] / "infra" / "trust-vm" / "bao_guard.py")
bg = importlib.util.module_from_spec(_SPEC)
sys.modules["bao_guard"] = bg  # dataclasses resolve types through sys.modules
_SPEC.loader.exec_module(bg)

OWN = 'path "secret/data/projects/alpha" { capabilities = ["read"] }\n'


def rules(findings, rule):
    return [f for f in findings if f.rule == rule]


class PolicyParser(unittest.TestCase):
    def test_hcl_with_comments_and_nested_braces(self):
        text = '''# header
        path "a/b" { capabilities = ["read", "list"] }  // trailing
        /* block */ path "c/*" {
          capabilities = ["update"]
          allowed_parameters = { "x" = [] }
        }'''
        parsed = bg.parse_policy(text)
        self.assertEqual(parsed["a/b"], {"capabilities": ["read", "list"], "extra": False})
        self.assertEqual(parsed["c/*"]["capabilities"], ["update"])
        self.assertTrue(parsed["c/*"]["extra"])

    def test_json_policy(self):
        parsed = bg.parse_policy('{"path": {"a": {"capabilities": ["read"]}}}')
        self.assertEqual(parsed, {"a": {"capabilities": ["read"], "extra": False}})

    def test_garbage_is_rejected(self):
        with self.assertRaises(ValueError):
            bg.parse_policy('path "a" { capabilities = ["read"]')
        with self.assertRaises(ValueError):
            bg.parse_policy("key = 1")

    def test_hash_ignores_trailing_whitespace(self):
        self.assertEqual(bg.policy_hash(OWN), bg.policy_hash("\n" + OWN.replace("}", "}   ") + "\n\n"))


class PolicyRules(unittest.TestCase):
    def test_clean_set_has_no_findings(self):
        policies = {
            "project-alpha": OWN,
            "pki-renew": 'path "pki_int/issue/server" { capabilities = ["update"] }',
            "raft-snapshot": 'path "sys/storage/raft/snapshot" { capabilities = ["read"] }',
            "admin": 'path "sys/*" { capabilities = ["sudo"] }',
            "default": 'path "cubbyhole/*" { capabilities = ["create"] }',
        }
        self.assertEqual(bg.check_policies(policies, {"admin"}), [])

    def test_project_reading_another_project_is_isolation_breach(self):
        text = OWN + 'path "secret/data/projects/beta" { capabilities = ["read"] }'
        self.assertEqual(len(rules(bg.check_policies({"project-alpha": text}, set()), "BG-ISOLATION")), 1)

    def test_project_wildcard_or_write_is_breach(self):
        wild = 'path "secret/data/projects/*" { capabilities = ["read"] }'
        write = 'path "secret/data/projects/alpha" { capabilities = ["read", "update"] }'
        for text in (wild, write):
            self.assertEqual(len(rules(bg.check_policies({"project-alpha": text}, set()), "BG-ISOLATION")), 1)

    def test_dangerous_paths_in_service_policies(self):
        bad = {
            "a": 'path "transit/keys/k/import" { capabilities = ["update"] }',
            "b": 'path "sys/storage/raft/snapshot-force" { capabilities = ["update"] }',
            "c": 'path "auth/approle/role/x/secret-id" { capabilities = ["update"] }',
            "d": 'path "secret/*" { capabilities = ["read"] }',
            "e": 'path "sys/audit" { capabilities = ["read", "sudo"] }',
            "f": 'path "sys/plugins/catalog" { capabilities = ["read"] }',
        }
        found = {f.subject for f in rules(bg.check_policies(bad, set()), "BG-PRIVILEGED")}
        self.assertEqual(found, set(bad))

    def test_deny_rules_are_fine(self):
        self.assertEqual(bg.check_policies({"x": 'path "sys/*" { capabilities = ["deny"] }'}, set()), [])


class AppRoleRules(unittest.TestCase):
    GOOD = {"token_policies": ["project-alpha"], "secret_id_bound_cidrs": ["192.0.2.5/32"],
            "token_bound_cidrs": ["192.0.2.5"], "token_ttl": 300, "token_max_ttl": 600}

    def test_good_role(self):
        self.assertEqual(bg.check_approle({"project-alpha": self.GOOD}), [])

    def test_extra_policy_unbound_and_long_ttl(self):
        role = dict(self.GOOD, token_policies=["project-alpha", "admin"], token_bound_cidrs=[], token_max_ttl=0)
        found = bg.check_approle({"project-alpha": role})
        self.assertEqual(len(found), 3)


class Advisories(unittest.TestCase):
    V = (2, 7, 3)

    def test_version_matching(self):
        cases = [
            ("<2.6.6, <2.7.3", "2.6.6, 2.7.3, 2.8.0", (2, 7, 3), "not_affected"),
            ("<2.6.6, <2.7.3", "2.6.6, 2.7.3", (2, 7, 2), "affected"),
            ("<2.7.1, <2.6.4", "2.7.1, 2.6.4", (2, 6, 3), "affected"),
            ("<2.7.1, <2.6.4", "2.7.1, 2.6.4", (2, 6, 4), "not_affected"),
            ("<= 2.5.3", "2.5.4", (2, 7, 3), "not_affected"),
            (">=2.2.0,<2.4.1", "2.4.2", (2, 1, 0), "not_affected"),
            ("<2.3.0", "2.3.0", (2, 2, 9), "affected"),
            ("<2.8.0", "", (2, 7, 3), "affected"),          # published without a fix
            ("<2.7.0", "", (2, 7, 3), "not_affected"),
            ("<2.6.0", "2.5.9, 2.7.0", (2, 6, 1), "review"),  # no fix on our line
        ]
        for rng, patched, version, expected in cases:
            with self.subTest(rng=rng, version=version):
                self.assertEqual(bg.advisory_status(version, rng, patched), expected)

    def adv(self, name, rng, patched, severity="high", **extra):
        return dict({"ghsa_id": "GHSA-test", "severity": severity, "summary": "s",
                     "vulnerabilities": [{"package": {"name": name}, "vulnerable_version_range": rng,
                                          "patched_versions": patched}]}, **extra)

    def test_core_unpatched_is_high(self):
        found = bg.check_advisories([self.adv("github.com/openbao/openbao/v2", "<2.8.0", "")], self.V, set())
        self.assertEqual([(f.rule, f.severity) for f in found], [("BG-ADVISORY", "high")])

    def test_patched_withdrawn_and_unused_plugins_are_quiet(self):
        advs = [
            self.adv("github.com/openbao/openbao", "<2.7.3", "2.7.3"),
            self.adv("github.com/openbao/openbao", "<2.8.0", "", withdrawn_at="2026-01-01"),
            self.adv("github.com/openbao/openbao-plugins/auth/ldap", "<0.2.0", "0.2.0"),
            self.adv("some/other/package", "<9.0.0", ""),
        ]
        self.assertEqual(bg.check_advisories(advs, self.V, {"approle", "kv"}), [])

    def test_mounted_plugin_counts(self):
        adv = self.adv("github.com/openbao/openbao-plugins/auth/ldap", "<0.2.0", "", severity="medium")
        self.assertEqual(len(bg.check_advisories([adv], self.V, {"ldap"})), 1)


class GuardPaths(unittest.TestCase):
    def test_override_must_stay_in_home(self):
        with mock.patch.dict(os.environ, {"BAO_GUARD_STATE": "../../etc/passwd"}):
            with self.assertRaises(bg.GuardUnchecked):
                bg.guard_path("BAO_GUARD_STATE", "x")
        with mock.patch.dict(os.environ, {"BAO_GUARD_STATE": "custom/last.json"}):
            self.assertEqual(bg.guard_path("BAO_GUARD_STATE", "x"), (Path.home() / "custom/last.json").resolve())


class StateDrift(unittest.TestCase):
    def state(self, **over):
        base = {"version": "2.7.3", "sealed": False, "standby": False,
                "policies": {"project-alpha": OWN}, "auth": {"approle/": "approle", "token/": "token"},
                "mounts": {"secret/": "kv", "pki/": "pki"}, "audit": {"file/": "file"},
                "approle_roles": {"project-alpha": AppRoleRules.GOOD}, "acme": {"pki/": False},
                "raft_peers": 1, "listeners": [{"config": {"address": "0.0.0.0:8200"}}],
                "unauth_endpoints": {"sys/generate-root/attempt": 405, "sys/rekey/init": 405}}
        base.update(over)
        return base

    def test_clean_state_against_own_baseline(self):
        st = self.state()
        self.assertEqual(bg.check_state(st, bg.baseline_from(st, ["admin"])), [])

    def test_drift_is_reported(self):
        baseline = bg.baseline_from(self.state(), ["admin"])
        st = self.state(version="2.7.4", auth={"approle/": "approle", "token/": "token", "userpass/": "userpass"},
                        audit={}, raft_peers=2,
                        policies={"project-alpha": OWN + "\n# edited",
                                  "new": 'path "kv/x" { capabilities = ["read"] }'})
        found = {f.rule for f in bg.check_state(st, baseline)}
        self.assertLessEqual({"BG-VERSION", "BG-AUTH", "BG-AUDIT", "BG-RAFT", "BG-POLICY"}, found)

    def test_runtime_rules_without_baseline(self):
        st = self.state(acme={"pki/": True}, unauth_endpoints={"sys/rekey/init": 200},
                        listeners=[{"config": {"address": "0.0.0.0:8200", "tls_disable": "true"}}], sealed=True)
        found = {f.rule for f in bg.check_state(st, None)}
        self.assertEqual(found, {"BG-ACME", "BG-UNAUTH", "BG-LISTENER", "BG-SEAL"})


if __name__ == "__main__":
    unittest.main()
