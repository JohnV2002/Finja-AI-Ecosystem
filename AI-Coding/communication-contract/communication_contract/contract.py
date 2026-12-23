"""
======================================================================
                        Communication Contract
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  communication_contract / contract.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 0.8.0
  Description: communication_contract.json: create, load, validate and
               derive open migration items (rules C1-C13).

  New in v0.6.0:
    - endpoint control: listen (port + scope), serves[].port,
      calls[].endpoint_env (CM-PORT-003, CM-ENDPOINT-001)
  New in v0.3.0:
    - params_schema and {placeholder} paths; checks split into helpers
  New in v0.2.0:
    - Service identity, served actions, called actions, transports,
      replay window, key provider, reasoned exceptions

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License.

======================================================================
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .detect import detect_project
from .rules import KNOWN_RULE_IDS
from .schema_lint import lint_schema

CONTRACT_FILE = "communication_contract.json"
SCHEMA_VERSION = "1.0"
SERVICE_ID = re.compile(r"^[a-z][a-z0-9-]{1,62}$")
ACTION = re.compile(r"^[a-z][a-z0-9_]*(?:\.[a-z0-9_]+)*\.v[1-9]\d*$")
ENV_PREFIX = re.compile(r"^[A-Z][A-Z0-9_]*_$")
METHODS = frozenset({"GET", "POST", "PUT", "PATCH", "DELETE"})
BODYLESS = frozenset({"GET", "DELETE"})
TRANSPORTS = frozenset({"tls", "loopback", "container_network", "ssh_tunnel"})
ON_DOWN = frozenset({"fail_closed", "fail_open"})
KEY_PROVIDERS = frozenset({"env-transitional", "openbao"})
PLACEHOLDER = re.compile(r"\{[a-z][a-z0-9_]{0,31}\}")
MAX_BODY = 1_048_576
SCOPES = ("loopback", "container_network", "lan", "public")
# Narrowest scope a served transport allows: a loopback or SSH-tunnel action must not be reachable wider.
TRANSPORT_SCOPE = {"loopback": "loopback", "ssh_tunnel": "loopback", "container_network": "container_network"}
ENV_NAME = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")


def _service_id(name: str) -> str:
    slug = re.sub(r"[^a-z0-9-]+", "-", name.lower()).strip("-")
    slug = slug if slug[:1].isalpha() else "svc-" + slug
    return slug[:63] if len(slug) >= 2 else "service"


def build_contract(path: str | Path) -> dict[str, Any]:
    profile = detect_project(path)
    service = _service_id(profile.project_id)
    return {
        "schema_version": SCHEMA_VERSION,
        "service": service,
        "keys": {"provider": "openbao", "bao_path": f"comm/{service}", "env_prefix": "JCOMM_KEY_"},
        "replay_window_seconds": 60,
        "listen": [],
        "serves": [],
        "calls": [],
        "exceptions": [],
        "scan_exclude": [],
    }


def write_contract(path: str | Path, *, force: bool = False) -> tuple[Path, bool]:
    root = Path(path).expanduser().resolve()
    target = root / CONTRACT_FILE
    if target.exists() and not force:
        return target, False
    target.write_text(json.dumps(build_contract(root), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return target, True


def load_contract(path: str | Path) -> dict[str, Any] | None:
    target = Path(path).expanduser().resolve() / CONTRACT_FILE
    if not target.is_file():
        return None
    try:
        data = json.loads(target.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _text(value: Any) -> str:
    return str(value or "").strip()


def _reasoned_list(data: dict[str, Any], key: str, problems: list[str], *, needs_rule: bool) -> None:
    items = data.get(key, [])
    if not isinstance(items, list):
        problems.append(f"{key} must be a list")
        return
    for index, item in enumerate(items):
        where = f"{key}[{index}]"
        if not isinstance(item, dict):
            problems.append(f"{where} must be an object")
            continue
        if not _text(item.get("path")):
            problems.append(f"{where}.path is required")
        if not _text(item.get("reason")):
            problems.append(f"{where}.reason is required (entries without a reason are ignored)")
        if needs_rule and item.get("rule") != "*" and item.get("rule") not in KNOWN_RULE_IDS:
            problems.append(f"{where}.rule must be a known CM rule ID or '*'")


def _check_schema_file(root: Path, entry: dict[str, Any], where: str, problems: list[str],
                       key: str = "schema") -> None:
    schema_path = (root / _text(entry.get(key))).resolve()
    if root not in schema_path.parents:
        problems.append(f"{where}.{key} must point to a file inside the project")
        return
    if not schema_path.is_file():
        problems.append(f"{where}.{key} file not found: {entry.get(key)}")
        return
    try:
        schema = json.loads(schema_path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        problems.append(f"{where}.{key} is not valid JSON")
        return
    problems.extend(f"{where}.{key} {problem}" for problem in lint_schema(schema, entry.get("action", "$")))


def _check_route(root: Path, entry: dict[str, Any], where: str, routes: set[tuple[str, str]],
                 problems: list[str]) -> str:
    method = _text(entry.get("method")).upper()
    path = _text(entry.get("path"))
    if method not in METHODS:
        problems.append(f"{where}.method must be one of {sorted(METHODS)}")
    if not path.startswith("/") or "?" in path or not path.isascii():
        problems.append(f"{where}.path must be an ASCII absolute path without a query")
    segments = path.split("/")
    templated = any("{" in part or "}" in part for part in segments)
    if any(("{" in part or "}" in part) and not PLACEHOLDER.fullmatch(part) for part in segments):
        problems.append(f"{where}.path placeholders must be whole segments like {{uuid}}")
    if _text(entry.get("params_schema")):
        _check_schema_file(root, entry, where, problems, "params_schema")
    elif templated:
        problems.append(f"{where}.params_schema is required for paths with placeholders")
    route = (method, PLACEHOLDER.sub("{}", path))
    if route in routes:
        problems.append(f"{where}: {method} {path} is declared twice")
    routes.add(route)
    return method


def _check_body(root: Path, entry: dict[str, Any], where: str, method: str, problems: list[str]) -> None:
    size = entry.get("max_bytes")
    if not isinstance(size, int) or isinstance(size, bool) or not 0 <= size <= MAX_BODY:
        problems.append(f"{where}.max_bytes must be 0..{MAX_BODY} (CM-SIZE-001)")
    elif size == 0:
        if method not in BODYLESS:
            problems.append(f"{where}: {method} actions carry a body; set max_bytes and a schema")
    elif not _text(entry.get("schema")):
        problems.append(f"{where}.schema is required for actions with a body")
    else:
        _check_schema_file(root, entry, where, problems)


def _check_callers(entry: dict[str, Any], where: str, service: str, problems: list[str]) -> None:
    callers = entry.get("callers")
    if not isinstance(callers, list) or not callers:
        problems.append(f"{where}.callers must list at least one calling service")
        return
    if any(not isinstance(c, str) or not SERVICE_ID.fullmatch(c) for c in callers):
        problems.append(f"{where}.callers contains invalid service ids")
    if len(set(map(str, callers))) != len(callers):
        problems.append(f"{where}.callers lists a service twice")
    if service in callers:
        problems.append(f"{where}.callers must not contain the service itself")


def _check_transport(entry: dict[str, Any], where: str, problems: list[str]) -> None:
    transport = entry.get("transport")
    if transport not in TRANSPORTS:
        problems.append(f"{where}.transport must be one of {sorted(TRANSPORTS)}")
    elif transport != "tls" and not _text(entry.get("transport_reason")):
        problems.append(f"{where}.transport_reason is required for {transport}")
    if not isinstance(entry.get("state_changing"), bool):
        problems.append(f"{where}.state_changing must be true or false")


def _check_listen(data: dict[str, Any], problems: list[str]) -> dict[int, str]:
    """listen entries as port -> scope; reports bad, repeated or unreasoned entries."""
    listen = data.get("listen", [])
    ports: dict[int, str] = {}
    if not isinstance(listen, list):
        problems.append("listen must be a list")
        return ports
    for index, entry in enumerate(listen):
        where = f"listen[{index}]"
        if not isinstance(entry, dict):
            problems.append(f"{where} must be an object")
            continue
        port, scope = entry.get("port"), entry.get("scope")
        if not isinstance(port, int) or isinstance(port, bool) or not 1 <= port <= 65535:
            problems.append(f"{where}.port must be 1..65535")
            continue
        if port in ports:
            problems.append(f"{where}: port {port} is declared twice")
        if scope not in SCOPES:
            problems.append(f"{where}.scope must be one of {list(SCOPES)}")
            continue
        if scope != "loopback" and not _text(entry.get("reason")):
            problems.append(f"{where}.reason is required for scope {scope}")
        ports[port] = scope
    return ports


def _check_port(entry: dict[str, Any], where: str, ports: dict[int, str], problems: list[str]) -> None:
    """serves[].port names a declared listener whose scope fits the action's transport (CM-PORT-003)."""
    if not ports:
        problems.append(f"{where}: declare the port it is served on in listen (CM-PORT-003)")
        return
    port = entry.get("port")
    if port is None:
        if len(ports) > 1:
            problems.append(f"{where}.port is required when listen declares more than one port")
            return
        port = next(iter(ports))
    if port not in ports:
        problems.append(f"{where}.port {port} is not declared in listen (CM-PORT-003)")
        return
    widest = TRANSPORT_SCOPE.get(str(entry.get("transport")))
    if widest is not None and SCOPES.index(ports[port]) > SCOPES.index(widest):
        problems.append(f"{where}: transport {entry.get('transport')} needs a {widest} listener, "
                        f"port {port} is {ports[port]}")


def _check_serves(root: Path, data: dict[str, Any], service: str, ports: dict[int, str],
                  problems: list[str]) -> None:
    serves = data.get("serves", [])
    if not isinstance(serves, list):
        problems.append("serves must be a list")
        return
    names: set[str] = set()
    routes: set[tuple[str, str]] = set()
    for index, entry in enumerate(serves):
        where = f"serves[{index}]"
        if not isinstance(entry, dict):
            problems.append(f"{where} must be an object")
            continue
        action = _text(entry.get("action"))
        if not ACTION.fullmatch(action):
            problems.append(f"{where}.action must look like 'area.verb.v1'")
        elif action in names:
            problems.append(f"{where}.action {action} is declared twice")
        names.add(action)
        method = _check_route(root, entry, where, routes, problems)
        _check_body(root, entry, where, method, problems)
        _check_callers(entry, where, service, problems)
        _check_transport(entry, where, problems)
        _check_port(entry, where, ports, problems)


def _check_calls(data: dict[str, Any], service: str, problems: list[str]) -> None:
    calls = data.get("calls", [])
    if not isinstance(calls, list):
        problems.append("calls must be a list")
        return
    seen: set[tuple[str, str]] = set()
    for index, entry in enumerate(calls):
        where = f"calls[{index}]"
        if not isinstance(entry, dict):
            problems.append(f"{where} must be an object")
            continue
        target = _text(entry.get("service"))
        action = _text(entry.get("action"))
        if not SERVICE_ID.fullmatch(target) or target == service:
            problems.append(f"{where}.service must be another service's id")
        if not ACTION.fullmatch(action):
            problems.append(f"{where}.action must look like 'area.verb.v1'")
        if (target, action) in seen:
            problems.append(f"{where}: {target} {action} is declared twice")
        seen.add((target, action))
        if not ENV_NAME.fullmatch(_text(entry.get("endpoint_env"))):
            problems.append(f"{where}.endpoint_env must name the runtime variable holding the "
                            "receiver's URL, like MSR_BOT_URL (CM-ENDPOINT-001)")
        on_down = entry.get("on_down")
        if on_down not in ON_DOWN:
            problems.append(f"{where}.on_down must be one of {sorted(ON_DOWN)}")
        elif on_down == "fail_open" and not _text(entry.get("reason")):
            problems.append(f"{where}.reason is required for fail_open")


def validate_contract(path: str | Path) -> list[str]:
    root = Path(path).expanduser().resolve()
    target = root / CONTRACT_FILE
    if not target.is_file():
        return [f"missing {CONTRACT_FILE} (run: communication-contract init .)"]
    try:
        data = json.loads(target.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        return [f"invalid contract JSON: {exc}"]
    if not isinstance(data, dict):
        return ["contract must be a JSON object"]
    if data.get("exempt") is True:
        return [] if _text(data.get("reason")) else ["exempt contracts need a reason"]
    problems: list[str] = []
    if data.get("schema_version") != SCHEMA_VERSION:
        problems.append(f"schema_version must be {SCHEMA_VERSION}")
    service = _text(data.get("service"))
    if not SERVICE_ID.fullmatch(service):
        problems.append("service must be a lowercase id like 'msr-bot' (CM-SHARED-001)")
    keys = data.get("keys") or {}
    if keys.get("provider") not in KEY_PROVIDERS:
        problems.append(f"keys.provider must be one of {sorted(KEY_PROVIDERS)}")
    if not ENV_PREFIX.fullmatch(_text(keys.get("env_prefix"))):
        problems.append("keys.env_prefix must look like JCOMM_KEY_")
    if keys.get("provider") == "openbao" and keys.get("bao_path") != f"comm/{service}":
        problems.append(f"keys.bao_path must be 'comm/{service}' (kv mount secret, one field per caller)")
    elif keys.get("provider") != "openbao" and "bao_path" in keys:
        problems.append("keys.bao_path only belongs to provider openbao")
    window = data.get("replay_window_seconds")
    if not isinstance(window, int) or isinstance(window, bool) or not 5 <= window <= 300:
        problems.append("replay_window_seconds must be an integer between 5 and 300")
    _check_serves(root, data, service, _check_listen(data, problems), problems)
    _check_calls(data, service, problems)
    _reasoned_list(data, "exceptions", problems, needs_rule=True)
    _reasoned_list(data, "scan_exclude", problems, needs_rule=False)
    return problems


def open_items(data: dict[str, Any]) -> list[str]:
    """Human-readable migration items derived from the contract (used by plan/preflight)."""
    items: list[str] = []
    if not data.get("serves") and not data.get("calls"):
        items.append("Declare every action this service serves and calls (CM-LINK-001); "
                     "set exempt with a reason if it talks to no other J. Apps service.")
    if (data.get("keys") or {}).get("provider") == "env-transitional":
        items.append("Caller keys come from the environment (transitional): move them to OpenBao "
                     "(provider openbao, scripts/comm-keys.sh ensure).")
    for entry in data.get("serves", []) or []:
        if isinstance(entry, dict) and entry.get("transport") not in (None, "tls"):
            items.append(f"{entry.get('action')}: plaintext transport '{entry.get('transport')}' "
                         "stays only while the stated reason holds.")
    for entry in data.get("listen", []) or []:
        if isinstance(entry, dict) and entry.get("scope") in ("lan", "public"):
            items.append(f"Port {entry.get('port')} listens {entry.get('scope')}: re-check the reason "
                         "and the firewall when the service changes.")
    for entry in data.get("calls", []) or []:
        if isinstance(entry, dict) and entry.get("on_down") == "fail_open":
            items.append(f"Call {entry.get('service')} {entry.get('action')} fails open: "
                         "re-check the reason when the link changes.")
    return items
