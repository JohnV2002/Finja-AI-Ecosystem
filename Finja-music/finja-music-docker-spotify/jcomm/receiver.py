"""
======================================================================
                        Communication Contract
======================================================================

  Project: Finja - Twitch Interactivity Suite
  Module:  jcomm / receiver.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 1.6.0
  Description: Framework-neutral receiver: declared action, signature,
               permission and schema in one call (rules C1-C6).

  New in v0.7.0:
    - Too deeply nested JSON, NaN/Infinity, dot segments and targets without a leading
      slash are refusals instead of crashes or accepted requests

  New in v0.6.0:
    - observer: Analytics Contract events per checked request (C13)
  New in v0.3.0:
    - path placeholders ({uuid}) and query parameters, checked against
      the action's params_schema; Accepted.params
  New in v0.2.0:
    - Receiver.from_contract reads communication_contract.json
    - env_keys loads caller keys while the trust tier is transitional

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License.

======================================================================
"""

from __future__ import annotations

import base64
import json
import os
import re
import time
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl

from .errors import Refusal
from .observe import PROJECT_ID, Observer, emit, request_event
from .replay import ReplayCache
from .schema import MAX_DEPTH, SchemaError, check_supported, nesting_depth, validate
from .signatures import MIN_KEY_BYTES, SERVICE_ID, KeyLookup, split_target, verify_request

CONTRACT_FILE = "communication_contract.json"
PLACEHOLDER = re.compile(r"\{([a-z][a-z0-9_]{0,31})\}")
SEGMENT = r"[A-Za-z0-9._~-]{1,128}"
MAX_QUERY_PARAMS = 32


def path_pattern(path: str) -> re.Pattern[str] | None:
    """Regex for a path with ``{name}`` segments, or None for a fixed path."""
    if "{" not in path and "}" not in path:
        return None
    parts = []
    for segment in path.split("/"):
        match = PLACEHOLDER.fullmatch(segment)
        if match:
            parts.append(f"(?P<{match.group(1)}>{SEGMENT})")
        elif "{" in segment or "}" in segment:
            raise ValueError(f"{path}: placeholders must be whole segments like {{uuid}}")
        else:
            parts.append(re.escape(segment))
    return re.compile("/".join(parts))


@dataclass(frozen=True)
class Action:
    """One declared action: where it lives, its schema, its size limit and its callers."""

    name: str
    method: str
    path: str
    schema: dict[str, Any] | None
    max_bytes: int
    callers: frozenset[str]
    params_schema: dict[str, Any] | None = None

    def __post_init__(self) -> None:
        if self.schema is not None:
            check_supported(self.schema, self.name)
        if self.params_schema is not None:
            check_supported(self.params_schema, self.name + ".params")
        if self.max_bytes > 0 and self.schema is None:
            raise ValueError(f"{self.name}: actions with a body need a schema")
        if path_pattern(self.path) is not None and self.params_schema is None:
            raise ValueError(f"{self.name}: actions with path placeholders need a params_schema")


@dataclass(frozen=True)
class Accepted:
    caller: str
    action: str
    data: Any
    params: Mapping[str, str] = field(default_factory=dict)


class Receiver:
    """Checks incoming requests against the declared actions.

    Use one instance per process. ``check`` raises :class:`Refusal`; answer
    with ``refusal.status`` and ``refusal.to_dict()`` plus your own error code.

    ``observer`` (optional) receives one Analytics Contract event per checked request:
    pass the project's analytics sender while analytics is enabled, else leave it None
    (no events, no timing, no extra work). ``project_id`` is the Analytics Contract id.
    """

    def __init__(self, actions: Iterable[Action], keys: KeyLookup, *,
                 replay: ReplayCache | None = None, observer: Observer | None = None,
                 project_id: str | None = None, service: str = "unknown") -> None:
        if observer is not None and not PROJECT_ID.fullmatch(project_id or ""):
            raise ValueError("an observer needs the Analytics Contract project_id (like 'mistress-raccoon')")
        self._observer = observer
        self._project_id = project_id or ""
        self._service = service
        self._routes: dict[tuple[str, str], Action] = {}
        self._templates: list[tuple[str, re.Pattern[str], Action]] = []
        for action in actions:
            route = (action.method.upper(), PLACEHOLDER.sub("{}", action.path))
            if route in self._routes or any((m, PLACEHOLDER.sub("{}", a.path)) == route
                                            for m, _, a in self._templates):
                raise ValueError(f"two actions share {route[0]} {route[1]}")
            pattern = path_pattern(action.path)
            if pattern is None:
                self._routes[route] = action
            else:
                self._templates.append((route[0], pattern, action))
        self._keys = keys
        self.replay = replay if replay is not None else ReplayCache()

    @classmethod
    def from_contract(cls, root: str | Path, keys: KeyLookup, *, replay: ReplayCache | None = None,
                      observer: Observer | None = None, project_id: str | None = None) -> Receiver:
        """Build the receiver from the project's communication_contract.json."""
        base = Path(root).resolve()
        contract = json.loads((base / CONTRACT_FILE).read_text(encoding="utf-8-sig"))
        actions = []
        for entry in contract.get("serves", []):
            actions.append(Action(entry["action"], entry["method"], entry["path"],
                                  _load_schema(base, entry, "schema"), int(entry["max_bytes"]),
                                  frozenset(entry["callers"]),
                                  _load_schema(base, entry, "params_schema")))
        window = int(contract.get("replay_window_seconds", 60))
        service = str(contract.get("service") or "unknown")
        return cls(actions, keys, replay=replay if replay is not None else ReplayCache(window),
                   observer=observer, project_id=project_id or service, service=service)

    def _find(self, method: str, path: str) -> tuple[Action, dict[str, str]]:
        if any(segment in {".", ".."} for segment in path.split("/")):
            raise Refusal("unknown-action", "dot segments are never a route")
        action = self._routes.get((method, path))
        if action is not None:
            return action, {}
        for verb, pattern, candidate in self._templates:
            match = pattern.fullmatch(path) if verb == method else None
            if match:
                return candidate, match.groupdict()
        raise Refusal("unknown-action")

    def check(self, method: str, target: str, headers: Mapping[str, str], body: bytes,
              *, now: float | None = None) -> Accepted:
        if self._observer is None:
            return self._check(method, target, headers, body, now)
        started = time.perf_counter()
        try:
            accepted = self._check(method, target, headers, body, now)
        except Refusal as refusal:
            elapsed = (time.perf_counter() - started) * 1000
            emit(self._observer, request_event(self._project_id, self._service, refusal.action, elapsed,
                                               refusal=refusal, caller=refusal.caller))
            raise
        elapsed = (time.perf_counter() - started) * 1000
        emit(self._observer, request_event(self._project_id, self._service, accepted.action, elapsed,
                                           caller=accepted.caller))
        return accepted

    def _check(self, method: str, target: str, headers: Mapping[str, str], body: bytes,
               now: float | None) -> Accepted:
        try:
            path, query = split_target(target)
        except ValueError:
            raise Refusal("unknown-action", "request target is not an absolute path") from None
        action, params = self._find(method.upper(), path)
        caller: str | None = None
        try:
            caller = verify_request(method, target, headers, body, keys=self._keys, replay=self.replay,
                                    max_bytes=action.max_bytes, now=now)
            return self._accept(action, caller, body, params, query)
        except Refusal as refusal:
            refusal.action, refusal.caller = action.name, caller
            raise

    @staticmethod
    def _accept(action: Action, caller: str, body: bytes, params: dict[str, str], query: str) -> Accepted:
        if caller not in action.callers:
            raise Refusal("forbidden")
        data: Any = None
        if action.schema is not None:
            data = _parse_json(body)
            try:
                validate(data, action.schema)
            except SchemaError as exc:
                raise Refusal("schema", str(exc)) from None
        elif body:
            raise Refusal("schema", "action takes no body")
        return Accepted(caller, action.name, data, _params(action, params, query))


def _reject_constant(name: str) -> None:
    raise ValueError(f"{name} is not JSON")


def _parse_json(body: bytes) -> Any:
    """Strict JSON: no NaN/Infinity, nesting checked before the parser can recurse."""
    if nesting_depth(body) > MAX_DEPTH + 1:
        raise Refusal("schema", "body is nested too deeply")
    try:
        return json.loads(body.decode("utf-8"), parse_constant=_reject_constant)
    except (UnicodeDecodeError, ValueError):  # JSONDecodeError is a ValueError
        raise Refusal("schema", "body is not JSON") from None


def env_keys(prefix: str = "JCOMM_KEY_", environ: Mapping[str, str] | None = None) -> dict[str, bytes]:
    """Caller keys from the environment while keys are transitional (``keys.provider = env-transitional``).

    ``JCOMM_KEY_MSR_VELOCITY=<base64url>`` becomes caller ``msr-velocity``.
    Values are never logged; a malformed or short key raises without echoing it.
    """
    source = os.environ if environ is None else environ
    keys: dict[str, bytes] = {}
    for name, value in source.items():
        if not name.startswith(prefix) or len(name) == len(prefix):
            continue
        caller = name[len(prefix):].lower().replace("_", "-")
        if not SERVICE_ID.fullmatch(caller):
            raise ValueError(f"{name}: not a valid caller id")
        try:
            key = base64.urlsafe_b64decode(value.strip() + "=" * (-len(value.strip()) % 4))
        except ValueError:  # binascii.Error is a ValueError
            raise ValueError(f"{name}: key is not base64url") from None
        if len(key) < MIN_KEY_BYTES:
            raise ValueError(f"{name}: key is shorter than {MIN_KEY_BYTES} bytes")
        keys[caller] = key
    return keys


def _load_schema(base: Path, entry: Mapping[str, Any], key: str) -> dict[str, Any] | None:
    if not entry.get(key):
        return None
    schema_path = (base / entry[key]).resolve()
    if base not in schema_path.parents:
        raise ValueError(f"{entry['action']}: {key} must live inside the project")
    return json.loads(schema_path.read_text(encoding="utf-8-sig"))


def _params(action: Action, params: dict[str, str], query: str) -> dict[str, str]:
    """Path and query parameters as one string map, checked against params_schema."""
    try:
        pairs = parse_qsl(query[1:], keep_blank_values=True, strict_parsing=bool(query[1:]),
                          max_num_fields=MAX_QUERY_PARAMS)
    except ValueError:
        raise Refusal("schema", "query is malformed") from None
    for name, value in pairs:
        if name in params:
            raise Refusal("schema", "query repeats a parameter")
        params[name] = value
    if action.params_schema is None:
        if params:
            raise Refusal("schema", "action takes no parameters")
        return params
    try:
        validate(params, action.params_schema, "$params")
    except SchemaError as exc:
        raise Refusal("schema", str(exc)) from None
    return params
