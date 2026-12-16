"""
======================================================================
                        Communication Contract
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  runtime/python/tests / test_jcomm.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 0.2.0
  Description: Tests for jcomm: RFC 9421 vector, tampering, replay,
               permissions, schemas and key loading.

  New in v0.2.0:
    - Fixed jcomm-v1 test vector shared with the Java reference

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License.

======================================================================
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jcomm import (  # noqa: E402
    Action, Receiver, Refusal, ReplayCache, SchemaError, check_supported, env_keys, sign_request, validate,
    verify_request,
)

KEY = bytes(range(32))
NOW = 1_765_000_000
NONCE = "AAAAAAAAAAAAAAAAAAAAAA"
BODY = b'{"player":"Raccoon"}'
SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "additionalProperties": False,
    "required": ["player"],
    "properties": {"player": {"type": "string", "minLength": 3, "maxLength": 16, "pattern": "^[A-Za-z0-9_]+$"}},
}


def signed(body: bytes = BODY, *, key_id: str = "msr-velocity", target: str = "/mc/v1/join?probe=1",
           now: int = NOW, nonce: str = NONCE, key: bytes = KEY) -> dict[str, str]:
    return sign_request("POST", target, body, key_id=key_id, key=key, now=now, nonce=nonce)


class Vector(unittest.TestCase):
    def test_signature_matches_a_hand_written_rfc9421_base(self) -> None:
        headers = signed()
        digest = "sha-256=:" + base64.b64encode(hashlib.sha256(BODY).digest()).decode() + ":"
        params = ('("@method" "@path" "@query" "content-digest");created=1765000000;'
                  'nonce="AAAAAAAAAAAAAAAAAAAAAA";keyid="msr-velocity";alg="hmac-sha256";tag="jcomm-v1"')
        base = (f'"@method": POST\n"@path": /mc/v1/join\n"@query": ?probe=1\n'
                f'"content-digest": {digest}\n"@signature-params": {params}').encode()
        expected = base64.b64encode(hmac.new(KEY, base, hashlib.sha256).digest()).decode()
        self.assertEqual(digest, headers["Content-Digest"])
        self.assertEqual("jcomm=" + params, headers["Signature-Input"])
        self.assertEqual(f"jcomm=:{expected}:", headers["Signature"])
        # Frozen value: the Java and JS implementations must produce exactly this.
        self.assertEqual("jcomm=:3Wqjehn9oNQAQd6w5HA/k32E2Tge23KNuD/ioLjqZs8=:", headers["Signature"])

    def test_empty_query_is_a_lone_question_mark(self) -> None:
        headers = signed(target="https://bot.example/mc/v1/join")
        cache = ReplayCache()
        self.assertEqual("msr-velocity", verify_request("POST", "/mc/v1/join", headers, BODY,
                                                        keys={"msr-velocity": KEY}, replay=cache, now=NOW))

    def test_production_nonces_are_random(self) -> None:
        one = sign_request("POST", "/x", b"", key_id="a-b", key=KEY)["Signature-Input"]
        two = sign_request("POST", "/x", b"", key_id="a-b", key=KEY)["Signature-Input"]
        self.assertNotEqual(one, two)

    def test_short_keys_and_bad_ids_are_refused_when_signing(self) -> None:
        with self.assertRaises(ValueError):
            sign_request("POST", "/x", b"", key_id="msr", key=b"short")
        with self.assertRaises(ValueError):
            sign_request("POST", "/x", b"", key_id="Bad_ID", key=KEY)


class Verify(unittest.TestCase):
    def verify(self, headers, body=BODY, *, target="/mc/v1/join?probe=1", method="POST", now=NOW,
               cache=None, keys=None, max_bytes=None):
        return verify_request(method, target, headers, body, keys=keys or {"msr-velocity": KEY},
                              replay=cache if cache is not None else ReplayCache(), now=now, max_bytes=max_bytes)

    def refused(self, reason, *args, **kwargs):
        with self.assertRaises(Refusal) as caught:
            self.verify(*args, **kwargs)
        self.assertEqual(reason, caught.exception.reason)
        return caught.exception

    def test_accepts_a_valid_request(self) -> None:
        self.assertEqual("msr-velocity", self.verify(signed()))

    def test_every_tampered_part_is_refused(self) -> None:
        self.refused("bad-digest", signed(), b'{"player":"Mallory"}')
        self.refused("bad-signature", signed(), method="PUT")
        self.refused("bad-signature", signed(), target="/mc/v1/ban?probe=1")
        self.refused("bad-signature", signed(), target="/mc/v1/join?probe=2")
        forged = signed(key=bytes(32))
        self.refused("bad-signature", forged)
        headers = signed()
        headers["Signature-Input"] = headers["Signature-Input"].replace("created=1765000000", "created=1765000001")
        self.refused("bad-signature", headers)

    def test_missing_repeated_and_malformed_headers(self) -> None:
        headers = signed()
        del headers["Signature"]
        self.refused("unsigned", headers)
        doubled = dict(signed())
        doubled["signature"] = doubled["Signature"]
        self.refused("unsigned", doubled)
        bad = signed()
        bad["Signature-Input"] = bad["Signature-Input"].replace('alg="hmac-sha256"', 'alg="none"')
        self.refused("bad-signature", bad)

    def test_time_window_and_unknown_caller(self) -> None:
        self.refused("expired", signed(), now=NOW + 61)
        self.refused("expired", signed(), now=NOW - 61)
        self.assertEqual("msr-velocity", self.verify(signed(), now=NOW + 60))
        self.refused("unknown-caller", signed(key_id="msr-lobby"))

    def test_replay_is_refused_but_a_fresh_nonce_passes(self) -> None:
        cache = ReplayCache()
        self.verify(signed(), cache=cache)
        error = self.refused("replay", signed(), cache=cache)
        self.assertEqual(409, error.status)
        self.verify(signed(nonce="BBBBBBBBBBBBBBBBBBBBBB"), cache=cache)

    def test_forged_requests_never_reach_the_replay_cache(self) -> None:
        cache = ReplayCache()
        self.refused("bad-signature", signed(key=bytes(32)), cache=cache)
        self.assertEqual(0, len(cache))

    def test_full_cache_fails_closed(self) -> None:
        cache = ReplayCache(max_entries=1)
        self.verify(signed(), cache=cache)
        self.refused("busy", signed(nonce="BBBBBBBBBBBBBBBBBBBBBB"), cache=cache)

    def test_size_limit_comes_first(self) -> None:
        error = self.refused("too-large", {}, b"x" * 11, max_bytes=10)
        self.assertEqual({"status": 413, "code": "COMM-640", "reason": "too-large"}, error.to_dict())


class Codes(unittest.TestCase):
    def test_every_reason_has_a_registered_comm_code(self) -> None:
        legend = json.loads((Path(__file__).resolve().parents[5] / "error_contract.json")
                            .read_text(encoding="utf-8-sig"))["namespaces"]["COMM"]["codes"]
        from jcomm import REASONS
        for reason, (_, code) in REASONS.items():
            self.assertIn(code.split("-")[1], legend, reason)


class Schemas(unittest.TestCase):
    def test_validator_enforces_the_subset(self) -> None:
        validate({"player": "Raccoon"}, SCHEMA)
        for bad, keyword in (({"player": "ab"}, "minLength"), ({"player": "a" * 17}, "maxLength"),
                             ({"player": "no spaces"}, "pattern"), ({}, "required"),
                             ({"player": "Raccoon", "op": True}, "additionalProperties"), ([], "type")):
            with self.assertRaises(SchemaError) as caught:
                validate(bad, SCHEMA)
            self.assertEqual(keyword, caught.exception.keyword)

    def test_errors_never_contain_the_value(self) -> None:
        with self.assertRaises(SchemaError) as caught:
            validate({"player": "secret value!"}, SCHEMA)
        self.assertNotIn("secret", str(caught.exception))

    def test_booleans_are_not_numbers(self) -> None:
        with self.assertRaises(SchemaError):
            validate(True, {"type": "integer"})
        with self.assertRaises(SchemaError):
            validate(True, {"enum": [1]})
        validate(3.0, {"type": "integer"})

    def test_unsupported_keywords_are_refused(self) -> None:
        with self.assertRaises(ValueError):
            check_supported({"type": "string", "format": "email"})
        with self.assertRaises(ValueError):
            check_supported({"type": "object", "properties": {"a": {"oneOf": []}}})


class ReceiverFlow(unittest.TestCase):
    def receiver(self) -> Receiver:
        action = Action("mc.join.check.v1", "POST", "/mc/v1/join", SCHEMA, 256, frozenset({"msr-velocity"}))
        return Receiver([action], {"msr-velocity": KEY, "msr-lobby": bytes(range(1, 33))})

    def test_accepts_and_returns_caller_action_and_data(self) -> None:
        result = self.receiver().check("POST", "/mc/v1/join?probe=1", signed(), BODY, now=NOW)
        self.assertEqual(("msr-velocity", "mc.join.check.v1", {"player": "Raccoon"}),
                         (result.caller, result.action, result.data))

    def test_known_caller_without_permission_is_forbidden(self) -> None:
        headers = signed(key_id="msr-lobby", key=bytes(range(1, 33)))
        with self.assertRaises(Refusal) as caught:
            self.receiver().check("POST", "/mc/v1/join?probe=1", headers, BODY, now=NOW)
        self.assertEqual("forbidden", caught.exception.reason)

    def test_unknown_action_and_schema_violation(self) -> None:
        with self.assertRaises(Refusal) as caught:
            self.receiver().check("POST", "/mc/v1/other", signed(target="/mc/v1/other"), BODY, now=NOW)
        self.assertEqual("unknown-action", caught.exception.reason)
        body = b'{"player":"Raccoon","admin":true}'
        with self.assertRaises(Refusal) as caught:
            self.receiver().check("POST", "/mc/v1/join", signed(body, target="/mc/v1/join"), body, now=NOW)
        self.assertEqual(("schema", 422), (caught.exception.reason, caught.exception.status))

    def test_from_contract_reads_actions_and_window(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "schemas").mkdir()
            (root / "schemas" / "join.json").write_text(json.dumps(SCHEMA), encoding="utf-8")
            (root / "communication_contract.json").write_text(json.dumps({
                "replay_window_seconds": 30,
                "serves": [{"action": "mc.join.check.v1", "method": "POST", "path": "/mc/v1/join",
                            "schema": "schemas/join.json", "max_bytes": 256, "callers": ["msr-velocity"]}],
            }), encoding="utf-8")
            receiver = Receiver.from_contract(root, {"msr-velocity": KEY})
            self.assertEqual(30, receiver.replay.window)
            self.assertEqual("msr-velocity",
                             receiver.check("POST", "/mc/v1/join?probe=1", signed(), BODY, now=NOW).caller)

    def test_schema_outside_the_project_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "communication_contract.json").write_text(json.dumps({"serves": [
                {"action": "a.v1", "method": "POST", "path": "/a", "schema": "../x.json", "max_bytes": 1,
                 "callers": ["b-c"]}]}), encoding="utf-8")
            with self.assertRaises(ValueError):
                Receiver.from_contract(tmp, {})


class Keys(unittest.TestCase):
    def test_env_keys(self) -> None:
        value = base64.urlsafe_b64encode(KEY).decode().rstrip("=")
        self.assertEqual({"msr-velocity": KEY}, env_keys(environ={"JCOMM_KEY_MSR_VELOCITY": value, "OTHER": "x"}))
        with self.assertRaises(ValueError) as caught:
            env_keys(environ={"JCOMM_KEY_SHORT": "c2hvcnQ"})
        self.assertNotIn("c2hvcnQ", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
