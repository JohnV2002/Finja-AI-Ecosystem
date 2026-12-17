"""
======================================================================
                        Communication Contract
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  communication_contract / rules.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 0.6.0
  Description: Scanner rules CM-* for service-to-service code
               (Python, Java, JavaScript/TypeScript, C#).

  New in v0.6.0:
    - endpoint control IDs: CM-PORT-001/002 (compose), CM-PORT-003 and
      CM-ENDPOINT-001 (contract)
  New in v0.3.1:
    - CM-SCHEMA-001 trusts files that check requests with a jcomm Receiver
  New in v0.2.0:
    - CM-AUTH-001/003, CM-ID-001, CM-SCHEMA-001, CM-TLS-001, CM-SIG-001

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License.

======================================================================
"""

from __future__ import annotations

import re

from .models import Rule

PY = frozenset({".py"})
JAVA = frozenset({".java", ".kt"})
JS = frozenset({".js", ".mjs", ".cjs", ".ts"})
CODE = PY | JAVA | JS | frozenset({".cs"})
SCANNED = CODE

# Files that already use the contract runtime or a real auth layer are not
# reported for missing auth.
_AUTH_PRESENT = re.compile(
    r"jcomm|Receiver\(|verify_request|Depends\(\s*\w*(?:auth|verify|require|caller|token)\w*"
    r"|@(?:login_required|requires_auth|auth_required)|Security\(|HTTPBearer|APIKeyHeader"
    r"|@web\.middleware|compare_digest|timingSafeEqual|add_middleware\(|app\.use\(\s*\w*auth"
    r"|middlewares\s*=\s*\[[^\]]*auth|before_request|passport\.authenticate|requireAuth",
    re.IGNORECASE,
)
_ROUTE_FILE = re.compile(
    r"@(?:app|api|router|r|bp|blueprint|routes)\.(?:post|put|patch|delete|route)\b"
    r"|\.add_(?:post|put|patch|delete)\(|\b(?:app|router)\.(?:post|put|patch|delete)\(",
)

RULES: tuple[Rule, ...] = (
    Rule(
        "CM-AUTH-001", "high", "State-changing route in a file without any caller authentication",
        "Check the caller with jcomm (Receiver.check / verify_request) or the framework's auth dependency.",
        re.compile(r"@(?:app|api|router|r|bp|blueprint|routes)\.(?:post|put|patch|delete)\(|"
                   r"\.add_(?:post|put|patch|delete)\(|\b(?:app|router)\.(?:post|put|patch|delete)\(\s*['\"]/"),
        extensions=PY | JS, file_unless=_AUTH_PRESENT,
    ),
    Rule(
        "CM-AUTH-003", "high", "Authentication is skipped when no credential is configured (fails open)",
        "Refuse to start (or refuse every request) when the key or token is missing; never accept unauthenticated.",
        re.compile(r"^\s*if\s+(?:not\s+\w*(?:token|secret|key|expected)\w*|"
                   r"\w*(?:token|secret|key|expected)\w*\s+is\s+None)\s*:\s*$", re.IGNORECASE),
        extensions=PY, next_line=re.compile(r"^\s*return(?:\s+True)?\s*$"),
    ),
    Rule(
        "CM-ID-001", "high", "Caller identity taken from a request header instead of a verified credential",
        "Derive the caller only from the verified signature (Accepted.caller); never trust X-...-Id style headers.",
        re.compile(r"(?:headers\.get\(\s*|headers\[\s*|getHeader\(\s*|header\(\s*|Header\(\s*alias\s*=\s*)"
                   r"['\"]x-[\w-]*(?:-id|-user|-approver|-caller|-service|-identity|-actor)['\"]"
                   r"|\bx_[a-z_]*(?:_id|_user|_approver|_caller|_service|_identity|_actor)\s*:[^=\n]*=\s*Header\(",
                   re.IGNORECASE),
    ),
    Rule(
        "CM-SCHEMA-001", "medium", "Request body is read without a declared schema",
        "Declare the action with a JSON Schema in communication_contract.json and validate it (jcomm Receiver).",
        re.compile(r"(?:async\s+)?def\s+\w+\([^)]*\b\w+\s*:\s*(?:dict|Dict\[[^\]]*\]|Any)\s*[,)=]"
                   r"|await\s+request\.json\(\)|request\.get_json\(|JSON\.parse\(\s*req\.body"),
        extensions=PY | JS, file_requires=_ROUTE_FILE, unless=re.compile(r"jcomm|validate\(|model_validate"),
        # A file that runs every request through a jcomm Receiver validated the body already.
        file_unless=re.compile(r"from\s+jcomm\s+import[^\n]*\bReceiver\b|\.check\(\s*request\.method"),
    ),
    Rule(
        "CM-TLS-001", "medium", "Plain http:// to a host that is not local",
        "Use https:// (TLS 1.3) off-host, or declare loopback / container network / SSH tunnel with a reason.",
        re.compile(r"['\"`]http://(?!localhost\b|127\.\d|0\.0\.0\.0|\[::1\]|host\.docker\.internal"
                   r"|[\w.-]+\.(?:local|localhost|test|internal)\b|\{|\$\{|%s|<)[^'\"`\s]{3,}"),
        extensions=CODE,
        unless=re.compile(r"w3\.org|xmlns|apache\.org/licenses|example\.(?:com|org|net)|schemas?\.|"
                          r"opensource\.org|purl\.org"),
    ),
    Rule(
        "CM-SIG-001", "medium", "Service call authenticated with a static Bearer token",
        "Sign service-to-service requests with jcomm (RFC 9421, one key per caller). Bearer stays for end-user tokens.",
        re.compile(r"['\"]Authorization['\"]\s*[:,]\s*(?:f?['\"]Bearer\s|['\"]Bearer\s['\"]\s*\+)"
                   r"|\.header\(\s*\"Authorization\"\s*,\s*\"Bearer\s\"\s*\+", re.IGNORECASE),
        extensions=CODE,
    ),
)
RULES_BY_ID = {rule.id: rule for rule in RULES}
# Contract-level rules (checked by validate, listed for exceptions and docs).
CONTRACT_RULES = {
    "CM-SIZE-001": "every served action declares max_bytes",
    "CM-SHARED-001": "one caller id per service; a key is never shared",
    "CM-LINK-001": "every action is declared (serves / calls)",
    "CM-PORT-003": "every served action runs on a port declared in listen, no wider than its transport",
    "CM-ENDPOINT-001": "every call names the runtime variable that holds the receiver's URL",
}
# Compose-file rules (scanner.scan_compose_file): published ports against listen.
COMPOSE_RULES = {
    "CM-PORT-001": "a published port is declared in listen",
    "CM-PORT-002": "a port is published no wider than its declared scope",
}
KNOWN_RULE_IDS = frozenset(RULES_BY_ID) | frozenset(CONTRACT_RULES) | frozenset(COMPOSE_RULES)
