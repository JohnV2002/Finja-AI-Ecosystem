"""
======================================================================
                        Communication Contract
======================================================================

  Project: Finja - Twitch Interactivity Suite
  Module:  jcomm / endpoints.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 1.6.0
  Description: Endpoint control (rule C12): a receiver listens only on
               declared ports and scopes, a caller only calls a safe
               endpoint from its runtime configuration.

  New in v0.6.0:
    - check_bind (listen ports and bind scope), call_endpoint

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License.

======================================================================
"""

from __future__ import annotations

import ipaddress
import json
import os
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from .errors import EndpointNotDeclared

CONTRACT_FILE = "communication_contract.json"
# Who can reach a listener, narrowest first.
SCOPES = ("loopback", "container_network", "lan", "public")
ENV_NAME = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")
# Inside a container the bind address is always "all interfaces"; what the host
# publishes is checked by the engine's compose scan (CM-PORT-001/002).
CONTAINER_MARKERS = ("/.dockerenv", "/run/.containerenv")
LOCAL_NAMES = frozenset({"localhost", "host.docker.internal"})


def _in_container() -> bool:
    return any(os.path.exists(marker) for marker in CONTAINER_MARKERS)


def _host_class(host: str) -> str:
    """'loopback', 'any' (all interfaces), 'private' or 'global' for a bind or call host."""
    name = host.strip().strip("[]").lower()
    if name in ("", "0.0.0.0", "::"):
        return "any"
    if name == "localhost":
        return "loopback"
    try:
        address = ipaddress.ip_address(name)
    except ValueError:
        return "global"  # a host name: assume it can be reached from anywhere
    if address.is_loopback:
        return "loopback"
    if address.is_unspecified:
        return "any"
    return "global" if address.is_global else "private"


def load_listen(root: str | Path) -> list[dict[str, Any]]:
    """The ``listen`` entries of the project's communication_contract.json."""
    contract = json.loads((Path(root).resolve() / CONTRACT_FILE).read_text(encoding="utf-8-sig"))
    listen = contract.get("listen") or []
    if not isinstance(listen, list):
        raise EndpointNotDeclared("listen must be a list in communication_contract.json")
    return [entry for entry in listen if isinstance(entry, dict)]


def check_bind(root: str | Path, host: str, port: int, *, in_container: bool | None = None) -> str:
    """Refuse to start a listener the contract does not declare; returns its scope.

    Call it right before binding. ``loopback`` listeners must bind a loopback address
    (inside a container: any address, the published port is checked by the compose scan);
    ``container_network`` and ``lan`` listeners must not bind a public address.
    """
    entry = next((e for e in load_listen(root) if e.get("port") == port), None)
    if entry is None:
        raise EndpointNotDeclared(f"port {port} is not declared in listen")
    scope = entry.get("scope")
    if scope not in SCOPES:
        raise EndpointNotDeclared(f"port {port}: scope must be one of {list(SCOPES)}")
    kind = _host_class(host)
    container = _in_container() if in_container is None else in_container
    allowed = {
        "loopback": {"loopback"} | ({"any", "private"} if container else set()),
        "container_network": {"loopback", "private", "any"},
        "lan": {"loopback", "private", "any"},
        "public": {"loopback", "private", "any", "global"},
    }[scope]
    if kind not in allowed:
        raise EndpointNotDeclared(f"port {port} is declared {scope}; binding a {kind} address widens it")
    return scope


def call_endpoint(env_name: str, environ: Mapping[str, str] | None = None) -> str:
    """The base URL a caller may use, read from the runtime variable named in ``calls[].endpoint_env``.

    https anywhere; plain http only to loopback or a single-label container service name
    (Docker network DNS). No credentials, query or fragment in the URL. The error names the
    variable, never its value.
    """
    if not ENV_NAME.fullmatch(env_name):
        raise EndpointNotDeclared("endpoint_env must be an UPPER_CASE variable name")
    source = os.environ if environ is None else environ
    value = (source.get(env_name) or "").strip()
    if not value:
        raise EndpointNotDeclared(f"{env_name} is not set")
    try:
        parts = urlsplit(value)
        port = parts.port
    except ValueError:
        raise EndpointNotDeclared(f"{env_name} is not a valid URL") from None
    host = (parts.hostname or "").lower()
    if parts.scheme not in ("https", "http") or not host:
        raise EndpointNotDeclared(f"{env_name} must be an https:// URL")
    if parts.username or parts.password or parts.query or parts.fragment:
        raise EndpointNotDeclared(f"{env_name} must not carry credentials, a query or a fragment")
    if port == 0:
        raise EndpointNotDeclared(f"{env_name} has an invalid port")
    if parts.scheme == "http" and not (host in LOCAL_NAMES or _host_class(host) == "loopback"
                                       or ("." not in host and ":" not in host)):
        raise EndpointNotDeclared(f"{env_name}: plain http is only allowed to loopback or a container service")
    return value.rstrip("/")
