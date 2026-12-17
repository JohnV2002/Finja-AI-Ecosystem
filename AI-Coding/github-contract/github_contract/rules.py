"""
======================================================================
                         GitHub Contract
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  github-contract / rules
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 1.4.1
  Description: Leak rules: secrets, provider tokens, credentials in URLs,
               private machine paths, LAN addresses and host names.

  New in v1.4.1:
    • String escapes such as e:\n are no longer read as drive paths

  New in v1.4.0:
    - Secret rules aligned with the Crypto Contract (CC-KEY-001..004):
      provider tokens, every private key block, credentials in any URL,
      unquoted .env-style secrets
    - Placeholders are judged by the value, not by words elsewhere on the line
    - CGNAT, IPv6 ULA / link-local addresses and LAN host names

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License.

======================================================================
"""

from __future__ import annotations

import re
from dataclasses import dataclass

I = re.IGNORECASE


@dataclass(frozen=True)
class LeakRule:
    rule: str
    severity: str
    message: str
    pattern: re.Pattern[str]
    # Named group "v" holds the secret value; a placeholder value is not a leak.
    checks_value: bool = False


# Values that only stand in for a secret.
PLACEHOLDER = re.compile(
    r"example|placeholder|changeme|change[_-]me|your[_-]|xxx|\*\*\*|dummy|sample|fake|redacted|replace[_-]?me"
    r"|^<.*>$|^\$?\{.*\}$|^\.\.\.|\.\.\.$|^test[_-]?|^none$|^null$|^false$|^true$",
    I,
)
# Runtime lookups are not literals.
RUNTIME_LOOKUP = re.compile(r"os\.environ|getenv|process\.env|System\.getenv|\$env:|\$\{|\{\{", I)

SECRET_RULES: tuple[LeakRule, ...] = (
    LeakRule("private_key_block", "critical", "Private key material must never be committed",
             re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |ENCRYPTED |PGP )?PRIVATE KEY(?: BLOCK)?-----")),
    LeakRule("provider_token", "critical", "Provider token (AWS, GitHub, Slack, OpenAI, Anthropic, Discord, "
             "Google, GitLab, Hugging Face)",
             re.compile(r"\bAKIA[0-9A-Z]{16}\b|\bgh[pousr]_[A-Za-z0-9]{36,}\b|\bgithub_pat_[A-Za-z0-9_]{60,}\b"
                        r"|\bxox[abprs]-[A-Za-z0-9-]{10,}\b|\bsk-(?:ant-|proj-)?[A-Za-z0-9_-]{32,}\b"
                        r"|\b[MNO][A-Za-z\d_-]{23,25}\.[A-Za-z\d_-]{6}\.[A-Za-z\d_-]{27,38}\b"
                        r"|\bAIza[0-9A-Za-z_-]{35}\b|\bglpat-[A-Za-z0-9_-]{20}\b|\bhf_[A-Za-z0-9]{34,}\b"
                        r"|discord(?:app)?\.com/api/webhooks/\d+/[A-Za-z0-9_-]{30,}")),
    LeakRule("oauth_password", "critical", "Twitch-style oauth: token literal",
             re.compile(r"(?i)\boauth:[a-z0-9]{20,}")),
    LeakRule("bearer_literal", "critical", "Bearer token literal",
             re.compile(r"(?i)\bbearer\s+(?P<v>[a-z0-9\-._~+/]{20,}=*)"), checks_value=True),
    LeakRule("url_credentials", "critical", "Credentials embedded in a URL (connection string)",
             re.compile(r"\b[a-z][a-z0-9+.-]*://[^\s/:@'\"]+:(?P<v>[^\s@'\"/]{3,})@", I), checks_value=True),
    LeakRule("hardcoded_secret", "critical", "Hard-coded secret assignment",
             re.compile(r"""\b[\w.-]*(?:password|passwd|pwd|secret|api_?key|apikey|access_?key|auth_?token|token"""
                        r"""|private_?key|client_secret|webhook_secret)[\w-]*['"]?\s*(?:=|:|=>|:=)\s*[rbuf]?"""
                        r"""['"](?P<v>[^'"\s]{8,})['"]""", I), checks_value=True),
    LeakRule("env_secret", "critical", "Secret value in an env-style assignment",
             re.compile(r"^\s*(?:-\s+)?(?:export\s+)?[A-Z0-9_]*(?:TOKEN|SECRET|PASSWORD|PASSWD|API_?KEY|APIKEY|PRIVATE_?KEY"
                        r"|ACCESS_?KEY|WEBHOOK)[A-Z0-9_]*=(?P<v>[^\s'\"#(){}\[\]]{8,})\s*(?:#.*)?$")
             , checks_value=True),
)

PRIVATE_PATH = re.compile(
    # drive letter paths; "e:\n" in a string literal is an escape, not a path
    r"(?i)(?<![A-Z0-9_])[A-Z]:(?:/|\\\\|\\(?![nrt](?:[\s\"'\\]|$)))[\w.$~-]"
    r"|\\\\[A-Z0-9._-]+[\\/]+[\w$.-]"  # UNC shares: \\host\share
    r"|(?<![A-Z0-9:/.])/(?:users|home)/[A-Z0-9._-]+(?:[\\/]|$)"  # home directories
)
LAN_ADDRESS = re.compile(
    r"\b192\.168\.\d{1,3}\.\d{1,3}\b|\b10\.\d{1,3}\.\d{1,3}\.\d{1,3}\b"
    r"|\b172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3}\b"
    r"|\b100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d{1,3}\.\d{1,3}\b"  # CGNAT / Tailscale
    r"|(?<![:\w])f[cd][0-9a-f]{2}:[0-9a-f:]*:[0-9a-f]{0,4}\b|(?<![:\w])fe80:[0-9a-f:]*:[0-9a-f]{0,4}\b",  # ULA, link-local
    I,
)
LAN_HOST = re.compile(r"(?<![\w.-])(?!host\.docker\.internal\b)(?:[a-z0-9][a-z0-9-]*\.)+"
                      r"(?:lan|home\.arpa|internal|local)\b(?![.\w-])", I)

PATH_ALLOW_HINTS = (
    "path/to", "path\\to", "<repo-path>", "<project-path>", "your/path", "your\\path",
    "%userprofile%", "$env:userprofile", "$home", "${home}", "path.home",
)


def is_placeholder(value: str) -> bool:
    """Values that only stand in for a secret, or identifiers rather than secrets."""
    if PLACEHOLDER.search(value) or len(set(value)) <= 2:
        return True
    if re.fullmatch(r"[a-z]+(?:[_.-][a-z]+)*", value) or re.fullmatch(r"[A-Z]+(?:_[A-Z]+)*", value):
        return True  # snake_case / CONSTANT identifiers such as "access_token"
    return bool(re.fullmatch(r"[a-z]+(?:[A-Z][a-z]+)+", value))  # camelCase identifier


def secret_hits(line: str) -> list[LeakRule]:
    hits = []
    for rule in SECRET_RULES:
        match = rule.pattern.search(line)
        if not match:
            continue
        if rule.checks_value and (RUNTIME_LOOKUP.search(line) or is_placeholder(match.group("v"))):
            continue
        hits.append(rule)
    return hits


def path_hit(line: str) -> str | None:
    """'private_path', 'lan_address', 'lan_host' or None."""
    low = line.lower()
    if PRIVATE_PATH.search(line) and not any(hint in low for hint in PATH_ALLOW_HINTS):
        return "private_path"
    if LAN_ADDRESS.search(line):
        return "lan_address"
    if LAN_HOST.search(line):
        return "lan_host"
    return None
