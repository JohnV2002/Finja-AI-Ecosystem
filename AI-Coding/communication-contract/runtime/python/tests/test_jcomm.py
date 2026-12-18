"""
======================================================================
                        Communication Contract
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  runtime/python/tests / test_jcomm.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 0.7.0
  Description: Tests for jcomm: RFC 9421 vector, tampering, replay,
               permissions, schemas, key loading, endpoint control and
               analytics events.

  New in v0.6.0:
    - endpoint control (check_bind, call_endpoint) and observer events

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
    Action, EndpointNotDeclared, Receiver, Refusal, ReplayCache, SchemaError, call_endpoint, call_event,
    check_bind, check_supported, env_keys, sign_request, validate, verify_request,
)
from jcomm.schema import nesting_depth

# The Analytics Contract's own validator checks the events when the sibling module is present.
ANALYTICS = Path(__file__).resolve().parents[4] / "analytics-contract"
sys.path.insert(0, str(ANALYTICS))
try:
    from analytics_contract.events import validate_event  # noqa: E402
except ImportError:  # running jcomm on its own, outside the Finja-AI-Ecosystem checkout
    validate_event = None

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
           now: int = NOW, nonce: str = NONCE, key: bytes = KEY, method: str = "POST") -> dict[str, str]:
    return sign_request(method, target, body, key_id=key_id, key=key, now=now, nonce=nonce)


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


PROBE = {"type": "object", "properties": {"probe": {"type": "string", "enum": ["1"]}},
         "additionalProperties": False}
UUID = "0f8fad5b-d9cb-469f-a165-70867728950e"
PLAYER_PARAMS = {"type": "object", "required": ["uuid"], "additionalProperties": False, "properties": {
    "uuid": {"type": "string", "pattern": "^[0-9a-f-]{36}$"},
    "name": {"type": "string", "minLength": 1, "maxLength": 32}}}


def refusal(receiver: Receiver, method: str, target: str, headers: dict[str, str], body: bytes) -> Refusal:
    """The Refusal ``check`` raises (one call inside assertRaises)."""
    try:
        receiver.check(method, target, headers, body, now=NOW)
    except Refusal as exc:
        return exc
    raise AssertionError("request was accepted")


class ReceiverFlow(unittest.TestCase):
    def receiver(self) -> Receiver:
        join = Action("mc.join.check.v1", "POST", "/mc/v1/join", SCHEMA, 256, frozenset({"msr-velocity"}),
                      PROBE)
        access = Action("mc.access.get.v1", "GET", "/mc/v1/access/{uuid}", None, 0,
                        frozenset({"msr-velocity"}), PLAYER_PARAMS)
        batch = Action("mc.access.batch.v1", "POST", "/mc/v1/access/batch", SCHEMA, 256,
                       frozenset({"msr-velocity"}))
        return Receiver([join, access, batch], {"msr-velocity": KEY, "msr-lobby": bytes(range(1, 33))})

    def test_accepts_and_returns_caller_action_and_data(self) -> None:
        result = self.receiver().check("POST", "/mc/v1/join?probe=1", signed(), BODY, now=NOW)
        self.assertEqual(("msr-velocity", "mc.join.check.v1", {"player": "Raccoon"}, {"probe": "1"}),
                         (result.caller, result.action, result.data, dict(result.params)))

    def test_known_caller_without_permission_is_forbidden(self) -> None:
        headers = signed(key_id="msr-lobby", key=bytes(range(1, 33)))
        caught = refusal(self.receiver(), "POST", "/mc/v1/join?probe=1", headers, BODY)
        self.assertEqual("forbidden", caught.reason)

    def test_unknown_action(self) -> None:
        caught = refusal(self.receiver(), "POST", "/mc/v1/other", signed(target="/mc/v1/other"), BODY)
        self.assertEqual("unknown-action", caught.reason)

    def test_schema_violation(self) -> None:
        body = b'{"player":"Raccoon","admin":true}'
        caught = refusal(self.receiver(), "POST", "/mc/v1/join", signed(body, target="/mc/v1/join"), body)
        self.assertEqual(("schema", 422, "COMM-650"), (caught.reason, caught.status, caught.code))

    def test_path_placeholder_and_query_become_params(self) -> None:
        target = f"/mc/v1/access/{UUID}?name=Raccoon+Den"
        result = self.receiver().check("GET", target, signed(b"", target=target, method="GET"), b"", now=NOW)
        self.assertEqual(("mc.access.get.v1", {"uuid": UUID, "name": "Raccoon Den"}),
                         (result.action, dict(result.params)))

    def test_fixed_path_wins_over_placeholder(self) -> None:
        target = "/mc/v1/access/batch"
        result = self.receiver().check("POST", target, signed(target=target), BODY, now=NOW)
        self.assertEqual("mc.access.batch.v1", result.action)

    def test_params_are_checked(self) -> None:
        cases = (("/mc/v1/access/not-a-uuid", "schema"),
                 (f"/mc/v1/access/{UUID}?name=a&name=b", "schema"),
                 (f"/mc/v1/access/{UUID}?admin=1", "schema"),
                 (f"/mc/v1/access/{UUID}/more", "unknown-action"),
                 ("/mc/v1/join?probe=2", "schema"))
        for target, reason in cases:
            method, body = ("POST", BODY) if "join" in target else ("GET", b"")
            caught = refusal(self.receiver(), method, target, signed(body, target=target, method=method), body)
            self.assertEqual(reason, caught.reason, target)

    def test_placeholder_paths_need_a_params_schema(self) -> None:
        callers = frozenset({"b-c"})
        with self.assertRaises(ValueError):
            Action("a.get.v1", "GET", "/a/{id}", None, 0, callers)
        with self.assertRaises(ValueError):
            Action("a.get.v1", "GET", "/a/x{id}", None, 0, callers, PROBE)

    def test_from_contract_reads_actions_and_window(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "schemas").mkdir()
            (root / "schemas" / "join.json").write_text(json.dumps(SCHEMA), encoding="utf-8")
            (root / "schemas" / "probe.json").write_text(json.dumps(PROBE), encoding="utf-8")
            (root / "communication_contract.json").write_text(json.dumps({
                "replay_window_seconds": 30,
                "serves": [{"action": "mc.join.check.v1", "method": "POST", "path": "/mc/v1/join",
                            "schema": "schemas/join.json", "params_schema": "schemas/probe.json",
                            "max_bytes": 256, "callers": ["msr-velocity"]}],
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


class Hardening(unittest.TestCase):
    """0.7.0: hostile bodies and targets are refusals, never crashes (Phase 6 inspection)."""

    def receiver(self, schema) -> Receiver:
        action = Action("x.v1", "POST", "/v1/x", schema, 1_048_576, frozenset({"msr-velocity"}))
        param = Action("x.get.v1", "GET", "/v1/x/{id}", None, 0, frozenset({"msr-velocity"}),
                       {"type": "object", "additionalProperties": False,
                        "properties": {"id": {"type": "string", "maxLength": 8}}})
        return Receiver([action, param], {"msr-velocity": KEY})

    def post(self, body: bytes, schema=None) -> Refusal:
        schema = schema if schema is not None else {"type": "object"}
        return refusal(self.receiver(schema), "POST", "/v1/x", signed(body, target="/v1/x"), body)

    def test_deep_nesting_is_refused_before_parsing(self) -> None:
        for depth in (40, 5000, 200_000):
            body = b'{"d":' + b"[" * depth + b"]" * depth + b"}"
            with self.subTest(depth=depth):
                self.assertEqual("schema", self.post(body).reason)

    def test_brackets_inside_strings_do_not_count(self) -> None:
        body = b'{"d":"' + b"[" * 500 + b'\\"' + b'"}'
        accepted = self.receiver({"type": "object"}).check("POST", "/v1/x", signed(body, target="/v1/x"), body, now=NOW)
        self.assertEqual("msr-velocity", accepted.caller)
        self.assertEqual(1, nesting_depth(b'{"s":"[[[[\\"]]]"}'))

    def test_nan_and_infinity_are_not_json(self) -> None:
        for literal in (b"NaN", b"Infinity", b"-Infinity"):
            with self.subTest(literal=literal):
                self.assertEqual("schema", self.post(b'{"d":' + literal + b"}").reason)

    def test_unique_items_use_json_equality(self) -> None:
        schema = {"type": "object", "properties": {"d": {"type": "array", "uniqueItems": True}}}
        for body in (b'{"d":[{"a":1,"b":2},{"b":2,"a":1}]}', b'{"d":[1,1.0]}'):
            with self.subTest(body=body):
                self.assertEqual("schema", self.post(body, schema).reason)
        ok = b'{"d":[1,true,"1",1.5]}'
        accepted = self.receiver(schema).check("POST", "/v1/x", signed(ok, target="/v1/x"), ok, now=NOW)
        self.assertEqual([1, True, "1", 1.5], accepted.data["d"])

    def test_dot_segments_and_relative_targets_are_unknown_actions(self) -> None:
        for target in ("/v1/x/..", "/v1/x/.", "/v1/./x", "v1/x", "*"):
            with self.subTest(target=target):
                self.assertEqual("unknown-action",
                                 refusal(self.receiver({"type": "object"}), "GET", target, {}, b"").reason)


class Keys(unittest.TestCase):
    def test_env_keys(self) -> None:
        value = base64.urlsafe_b64encode(KEY).decode().rstrip("=")
        self.assertEqual({"msr-velocity": KEY}, env_keys(environ={"JCOMM_KEY_MSR_VELOCITY": value, "OTHER": "x"}))
        with self.assertRaises(ValueError) as caught:
            env_keys(environ={"JCOMM_KEY_SHORT": "c2hvcnQ"})
        self.assertNotIn("c2hvcnQ", str(caught.exception))


class Endpoints(unittest.TestCase):
    def contract(self, tmp: str, *listen: dict) -> str:
        (Path(tmp) / "communication_contract.json").write_text(json.dumps({"listen": list(listen)}),
                                                              encoding="utf-8")
        return tmp

    def test_declared_ports_and_scopes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = self.contract(tmp, {"port": 8787, "scope": "loopback"},
                                 {"port": 9000, "scope": "container_network", "reason": "compose net"},
                                 {"port": 443, "scope": "public", "reason": "website"})
            self.assertEqual("loopback", check_bind(root, "127.0.0.1", 8787, in_container=False))
            self.assertEqual("loopback", check_bind(root, "0.0.0.0", 8787, in_container=True))
            self.assertEqual("container_network", check_bind(root, "0.0.0.0", 9000, in_container=False))
            self.assertEqual("public", check_bind(root, "8.8.8.8", 443, in_container=False))
            # github-contract: allow lan_address private-address fixture for the bind-scope check
            for host, port in (("0.0.0.0", 8787), ("192.168.1.5", 8787), ("8.8.8.8", 9000),
                               ("127.0.0.1", 8080)):
                with self.assertRaises(EndpointNotDeclared) as caught:
                    check_bind(root, host, port, in_container=False)
                self.assertTrue(str(caught.exception).startswith("COMM-110"))

    def test_call_endpoint(self) -> None:
        env = {"OK": "https://bot.example/mc/", "LOCAL": "http://127.0.0.1:8787", "SVC": "http://msr-bot:8787",
               "PLAIN": "http://bot.example", "CREDS": "https://user:pw@bot.example", "QUERY": "https://a.example/?k=v",
               "FTP": "ftp://a.example", "BADPORT": "https://a.example:99999"}
        self.assertEqual("https://bot.example/mc", call_endpoint("OK", env))
        self.assertEqual("http://127.0.0.1:8787", call_endpoint("LOCAL", env))
        self.assertEqual("http://msr-bot:8787", call_endpoint("SVC", env))
        for name in ("PLAIN", "CREDS", "QUERY", "FTP", "BADPORT", "MISSING", "lower"):
            with self.assertRaises(EndpointNotDeclared) as caught:
                call_endpoint(name, env)
            self.assertNotIn("pw", str(caught.exception))
            self.assertNotIn("bot.example", str(caught.exception))


class Observer(unittest.TestCase):
    def receiver(self, events: list) -> Receiver:
        join = Action("mc.join.check.v1", "POST", "/mc/v1/join", SCHEMA, 256, frozenset({"msr-velocity"}),
                      PROBE)
        return Receiver([join], {"msr-velocity": KEY, "msr-lobby": bytes(range(1, 33))},
                        observer=events.append, project_id="mistress-raccoon", service="msr-bot")

    def assert_valid(self, event: dict) -> None:
        if validate_event is not None:
            self.assertEqual([], validate_event(event))
        text = json.dumps(event)
        for secret in ("Raccoon", "/mc/v1", "probe", "jcomm=", "Signature"):
            self.assertNotIn(secret, text)

    def test_accepted_request_is_a_timing(self) -> None:
        events: list = []
        self.receiver(events).check("POST", "/mc/v1/join?probe=1", signed(), BODY, now=NOW)
        (event,) = events
        self.assert_valid(event)
        self.assertEqual(("comm.request", "timing", "success", "mistress-raccoon"),
                         (event["event_name"], event["kind"], event["outcome"], event["project_id"]))
        self.assertEqual({"x_service": "msr-bot", "x_caller": "msr-velocity"}, event["extensions"])
        self.assertEqual("mc.join.check.v1", event["tags"]["operation"])

    def test_refusals_are_error_events_with_comm_codes(self) -> None:
        events: list = []
        receiver = self.receiver(events)
        forged = signed(key_id="msr-velocity", key=bytes(range(2, 34)))
        cases = ((forged, "bad-signature", None), (signed(key_id="msr-lobby", key=bytes(range(1, 33))),
                                                    "forbidden", "msr-lobby"))
        for headers, reason, caller in cases:
            with self.assertRaises(Refusal):
                receiver.check("POST", "/mc/v1/join?probe=1", headers, BODY, now=NOW)
            event = events[-1]
            self.assert_valid(event)
            self.assertEqual(("error", reason), (event["kind"], event["extensions"]["x_reason"]))
            self.assertEqual(caller, event["extensions"].get("x_caller"))  # unverified keyid never reported
            self.assertEqual("communication_contract.json", event["error"]["affected_file"])
        with self.assertRaises(Refusal):
            receiver.check("POST", "/mc/v1/../../etc", signed(target="/mc/v1/../../etc"), BODY, now=NOW)
        self.assertEqual(("COMM-620", "unknown"), (events[-1]["error"]["code"], events[-1]["tags"]["operation"]))
        self.assertEqual(3, len({e["event_id"] for e in events}))

    def test_broken_observer_never_changes_the_verdict(self) -> None:
        def broken(_event: dict) -> None:
            raise RuntimeError("collector down")
        join = Action("mc.join.check.v1", "POST", "/mc/v1/join", SCHEMA, 256, frozenset({"msr-velocity"}), PROBE)
        receiver = Receiver([join], {"msr-velocity": KEY}, observer=broken, project_id="msr")
        self.assertEqual("msr-velocity", receiver.check("POST", "/mc/v1/join?probe=1", signed(), BODY, now=NOW).caller)
        with self.assertRaises(ValueError):
            Receiver([join], {}, observer=broken)

    def test_call_events(self) -> None:
        ok = call_event("msr-plugins", "msr-bot", "mc.access.get.v1", 12.3456, status=200)
        refused = call_event("msr-plugins", "msr-bot", "mc.access.get.v1", 4, status=409, code="COMM-430")
        timeout = call_event("msr-plugins", "msr-bot", "mc.access.get.v1", 750, failure="timeout")
        for event in (ok, refused, timeout):
            self.assert_valid(event)
        self.assertEqual(("timing", "success", 12.346), (ok["kind"], ok["outcome"], ok["duration_ms"]))
        self.assertEqual(("error", "COMM-430"), (refused["kind"], refused["error"]["code"]))
        self.assertEqual(("timing", "failure", "timeout"),
                         (timeout["kind"], timeout["outcome"], timeout["extensions"]["x_failure"]))
        with self.assertRaises(ValueError):
            call_event("msr-plugins", "msr-bot", "a.v1", 1, failure="boom")


if __name__ == "__main__":
    unittest.main()
