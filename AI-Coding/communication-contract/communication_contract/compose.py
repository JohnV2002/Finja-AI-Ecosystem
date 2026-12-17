"""
======================================================================
                        Communication Contract
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  communication_contract / compose.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 0.6.0
  Description: Endpoint control in Docker Compose files: every published
               port is declared in listen and published no wider than
               its scope (CM-PORT-001, CM-PORT-002).

  New in v0.6.0:
    - published ports (short and long syntax) against listen

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License.

======================================================================
"""

from __future__ import annotations

import fnmatch
import ipaddress
import re
from collections.abc import Callable
from dataclasses import dataclass

from .models import Finding

COMPOSE_FILES = ("docker-compose*.yml", "docker-compose*.yaml", "compose*.yml", "compose*.yaml")
MAX_RANGE = 100
_KEY = re.compile(r"^(?P<indent>\s*)(?:-\s+)?(?P<key>[A-Za-z_][\w-]*)\s*:\s*(?P<value>.*)$")
_ITEM = re.compile(r"^(?P<indent>\s*)-\s*(?P<value>.*)$")
_LONG_KEY = re.compile(r"^[A-Za-z_][\w-]*\s*:(?:\s|$)")
_VAR = re.compile(r"\$\{[A-Za-z_]\w*(?::?-(?P<default>[^}]*))?\}")

FIX_DECLARE = "Declare the port in communication_contract.json listen (port + scope + reason), or stop publishing it."
FIX_SCOPE = ("Publish loopback listeners as '127.0.0.1:<port>:<port>'; container_network listeners use "
             "'expose' or the compose network instead of 'ports'.")


@dataclass
class Published:
    line: int
    host_ip: str
    ports: list[int] | None  # None: the host port is random or cannot be read
    text: str


def is_compose(name: str) -> bool:
    return any(fnmatch.fnmatch(name.lower(), pattern) for pattern in COMPOSE_FILES)


def _value(raw: str) -> str:
    text = raw.split(" #", 1)[0].strip().strip("'\"")
    return _VAR.sub(lambda m: m.group("default") if m.group("default") is not None else "?", text)


def _port_list(text: str) -> list[int] | None:
    first, _, last = text.partition("-")
    if not first.isdigit() or (last and not last.isdigit()):
        return None
    start, end = int(first), int(last or first)
    if not 1 <= start <= end <= 65535 or end - start >= MAX_RANGE:
        return None
    return list(range(start, end + 1))


def _short(value: str, line: int) -> Published:
    text = value.split("/", 1)[0]  # drop /tcp, /udp
    host_ip = ""
    if text.startswith("["):  # [::1]:8080:80
        host_ip, _, text = text[1:].partition("]")
        text = text.lstrip(":")
    parts = text.split(":")
    if len(parts) == 3:
        host_ip, host, _container = parts
    elif len(parts) == 2:
        host = parts[0]
    else:
        host = ""  # only the container port: Docker picks a random host port on every interface
    return Published(line, host_ip, _port_list(host) if host else None, value)


def published_ports(text: str) -> list[Published]:
    """Ports a compose file publishes on the host, short (`- "127.0.0.1:80:80"`) and long syntax."""
    result: list[Published] = []
    ports_indent: int | None = None
    long_item: Published | None = None
    for number, raw in enumerate(text.splitlines(), start=1):
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip())
        if ports_indent is not None and indent <= ports_indent and not raw.lstrip().startswith("-"):
            ports_indent, long_item = None, None
        key = _KEY.match(raw)
        if ports_indent is None:
            if key and key.group("key") == "ports":
                flow = key.group("value").split(" #", 1)[0].strip()
                if not flow:
                    ports_indent = indent
                elif flow.startswith("[") and flow.endswith("]"):  # ports: ["127.0.0.1:80:80"]
                    result.extend(_short(_value(part), number) for part in flow[1:-1].split(",") if part.strip())
            continue
        item = _ITEM.match(raw)
        if item and not _LONG_KEY.match(item.group("value")):
            long_item = None
            result.append(_short(_value(item.group("value")), number))
            continue
        if item:  # "- target: 80" starts a long-syntax entry
            long_item = Published(number, "", None, raw.strip())
            result.append(long_item)
        if key and long_item is not None:
            value = _value(key.group("value"))
            if key.group("key") == "published":
                long_item.ports = _port_list(value)
            elif key.group("key") == "host_ip":
                long_item.host_ip = value
    return result


def _is_loopback(host_ip: str) -> bool:
    name = host_ip.strip("[]").lower()
    if name == "localhost":
        return True
    try:
        return ipaddress.ip_address(name).is_loopback
    except ValueError:
        return False


def check_compose(rel: str, text: str, listen: dict[int, str],
                  allowed: Callable[[int], set[str]]) -> list[Finding]:
    """Findings for one compose file. ``allowed(line)`` returns the rule IDs allowed inline there."""
    findings: list[Finding] = []
    for entry in published_ports(text):
        rules = allowed(entry.line)
        snippet = entry.text[:160]
        if entry.ports is None or any(port not in listen for port in entry.ports):
            if "CM-PORT-001" not in rules:
                findings.append(Finding("CM-PORT-001", "high", rel, entry.line,
                                        "Published port is not declared in listen", FIX_DECLARE, snippet))
            continue
        scopes = {listen[port] for port in entry.ports}
        too_wide = ("container_network" in scopes
                    or ("loopback" in scopes and not _is_loopback(entry.host_ip)))
        if too_wide and "CM-PORT-002" not in rules:
            findings.append(Finding("CM-PORT-002", "high", rel, entry.line,
                                    "Port is published wider than its declared scope", FIX_SCOPE, snippet))
    return findings
