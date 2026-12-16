"""
======================================================================
                        Communication Contract
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  jcomm / receiver.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 0.2.0
  Description: Framework-neutral receiver: declared action, signature,
               permission and schema in one call (rules C1-C6).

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
import binascii
import json
import os
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .errors import Refusal
from .replay import ReplayCache
from .schema import SchemaError, check_supported, validate
from .signatures import MIN_KEY_BYTES, SERVICE_ID, KeyLookup, split_target, verify_request

CONTRACT_FILE = "communication_contract.json"


@dataclass(frozen=True)
class Action:
    """One declared action: where it lives, its schema, its size limit and its callers."""

    name: str
    method: str
    path: str
    schema: dict[str, Any] | None
    max_bytes: int
    callers: frozenset[str]

    def __post_init__(self) -> None:
        if self.schema is not None:
            check_supported(self.schema, self.name)
        if self.max_bytes > 0 and self.schema is None:
            raise ValueError(f"{self.name}: actions with a body need a schema")


@dataclass(frozen=True)
class Accepted:
    caller: str
    action: str
    data: Any


class Receiver:
    """Checks incoming requests against the declared actions.

    Use one instance per process. ``check`` raises :class:`Refusal`; answer
    with ``refusal.status`` and ``refusal.to_dict()`` plus your own error code.
    """

    def __init__(self, actions: Iterable[Action], keys: KeyLookup, *,
                 replay: ReplayCache | None = None) -> None:
        self._routes: dict[tuple[str, str], Action] = {}
        for action in actions:
            route = (action.method.upper(), action.path)
            if route in self._routes:
                raise ValueError(f"two actions share {route[0]} {route[1]}")
            self._routes[route] = action
        self._keys = keys
        self.replay = replay if replay is not None else ReplayCache()

    @classmethod
    def from_contract(cls, root: str | Path, keys: KeyLookup, *,
                      replay: ReplayCache | None = None) -> Receiver:
        """Build the receiver from the project's communication_contract.json."""
        base = Path(root).resolve()
        contract = json.loads((base / CONTRACT_FILE).read_text(encoding="utf-8-sig"))
        actions = []
        for entry in contract.get("serves", []):
            schema = None
            if entry.get("schema"):
                schema_path = (base / entry["schema"]).resolve()
                if base not in schema_path.parents:
                    raise ValueError(f"{entry['action']}: schema must live inside the project")
                schema = json.loads(schema_path.read_text(encoding="utf-8-sig"))
            actions.append(Action(entry["action"], entry["method"], entry["path"], schema,
                                  int(entry["max_bytes"]), frozenset(entry["callers"])))
        window = int(contract.get("replay_window_seconds", 60))
        return cls(actions, keys, replay=replay if replay is not None else ReplayCache(window))

    def check(self, method: str, target: str, headers: Mapping[str, str], body: bytes,
              *, now: float | None = None) -> Accepted:
        path, _ = split_target(target)
        action = self._routes.get((method.upper(), path))
        if action is None:
            raise Refusal("unknown-action")
        caller = verify_request(method, target, headers, body, keys=self._keys, replay=self.replay,
                                max_bytes=action.max_bytes, now=now)
        if caller not in action.callers:
            raise Refusal("forbidden")
        data: Any = None
        if action.schema is not None:
            try:
                data = json.loads(body.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                raise Refusal("schema", "body is not JSON") from None
            try:
                validate(data, action.schema)
            except SchemaError as exc:
                raise Refusal("schema", str(exc)) from None
        elif body:
            raise Refusal("schema", "action takes no body")
        return Accepted(caller, action.name, data)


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
        except (binascii.Error, ValueError):
            raise ValueError(f"{name}: key is not base64url") from None
        if len(key) < MIN_KEY_BYTES:
            raise ValueError(f"{name}: key is shorter than {MIN_KEY_BYTES} bytes")
        keys[caller] = key
    return keys
