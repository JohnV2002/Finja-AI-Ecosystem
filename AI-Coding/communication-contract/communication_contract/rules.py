"""
======================================================================
                        Communication Contract
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  communication_contract / rules.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 0.8.0
  Description: Scanner rules CM-* for service-to-service code
               (Python, Java, Kotlin, JavaScript/TypeScript, C#, Go, PHP).

  New in v0.7.0:
    - Routes, fail-open checks, identity headers and Bearer/API-key calls in Java, Kotlin,
      C#, Go and PHP; identity from body fields; files answering 401/403 count as
      authenticated; X-Request-Id style headers are not identities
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
JAVA = frozenset({".java", ".kt", ".kts"})
JS = frozenset({".js", ".mjs", ".cjs", ".ts"})
GO = frozenset({".go"})
PHP = frozenset({".php"})
CS = frozenset({".cs"})
CODE = PY | JAVA | JS | CS | GO | PHP
SCANNED = CODE
_I = re.IGNORECASE

# Files that already use the contract runtime or a real auth layer are not
# reported for missing auth. A file that answers 401/403 itself checks its caller.
_AUTH_PRESENT = re.compile(
    r"jcomm|Receiver\(|verify_request|Depends\(\s*\w*(?:auth|verify|require|caller|token|user|session)\w*"
    r"|@(?:login_required|requires_auth|auth_required)|Security\(|HTTPBearer|APIKeyHeader"
    r"|@web\.middleware|compare_digest|timingSafeEqual|add_middleware\(|app\.use\(\s*\w*auth"
    r"|middlewares\s*=\s*\[[^\]]*auth|before_request|passport\.authenticate|requireAuth"
    # Java / Kotlin
    r"|@PreAuthorize|@Secured|@RolesAllowed|SecurityFilterChain|authorizeHttpRequests|JcommVerifier"
    r"|\bauthenticate\s*\(|MessageDigest\.isEqual"
    # C#
    r"|RequireAuthorization\(|\[Authorize\b|FixedTimeEquals"
    # Go
    r"|subtle\.ConstantTimeCompare|\bauth\w*Middleware\b|\.Use\(\s*\w*[Aa]uth"
    # PHP
    r"|hash_equals|->middleware\(\s*['\"]auth|Auth::(?:check|user|guard)"
    # an explicit 401/403 answer
    r"|status_code\s*=\s*40[13]\b|HTTPException\(\s*(?:status_code\s*=\s*)?40[13]\b|status\.HTTP_40[13]"
    r"|abort\(\s*40[13]\b|sendStatus\(\s*40[13]\b|\.status\(\s*40[13]\b|http\.Status(?:Unauthorized|Forbidden)"
    r"|Results\.(?:Unauthorized|Forbid)\(|HttpStatus\.(?:UNAUTHORIZED|FORBIDDEN)|HttpStatusCode\.(?:Unauthorized|Forbidden)"
    r"|http_response_code\(\s*40[13]\b",
    _I,
)
_ROUTE_FILE = re.compile(
    r"@(?:app|api|router|r|bp|blueprint|routes)\.(?:post|put|patch|delete|route)\b"
    r"|\.add_(?:post|put|patch|delete)\(|\b(?:app|router)\.(?:post|put|patch|delete)\(",
)
_SECRET_NAME = r"[\w.$]*(?:token|secret|key|expected|password)\w*"  # github-contract: allow hardcoded_secret regex fragment for variable names, not a value
_IDENTITY = r"(?:user|approver|caller|service|identity|actor|client|app|account)"

RULES: tuple[Rule, ...] = (
    Rule(
        "CM-AUTH-001", "high", "State-changing route in a file without any caller authentication",
        "Check the caller with jcomm (Receiver.check / verify_request) or the framework's auth dependency.",
        re.compile(
            r"@(?:app|api|router|r|bp|blueprint|routes)\.(?:post|put|patch|delete)\("
            r"|\.add_(?:post|put|patch|delete)\(|\b(?:app|router)\.(?:post|put|patch|delete)\(\s*['\"]/"
            # Spring, JAX-RS, Ktor
            r"|@(?:Post|Put|Patch|Delete)Mapping\b"
            r"|@RequestMapping\([^)]*RequestMethod\.(?:POST|PUT|PATCH|DELETE)|^\s*@(?:POST|PUT|PATCH|DELETE)\s*(?://.*)?$"
            r"|^\s*(?:post|put|patch|delete)\s*\(\s*\"/"
            # ASP.NET
            r"|\.Map(?:Post|Put|Patch|Delete)\(|\[Http(?:Post|Put|Patch|Delete)\b"
            # Go: net/http, gin/echo, chi
            r"|\bhttp\.HandleFunc\(|\.(?:POST|PUT|PATCH|DELETE)\(\s*\"/|\b\w+\.(?:Post|Put|Patch|Delete)\(\s*\"/"
            # PHP: plain, Laravel, Slim
            r"|\$_SERVER\[\s*['\"]REQUEST_METHOD['\"]\s*\]\s*===?\s*['\"](?:POST|PUT|PATCH|DELETE)['\"]"
            r"|Route::(?:post|put|patch|delete)\(|\$app->(?:post|put|patch|delete)\("),
        extensions=CODE, file_unless=_AUTH_PRESENT,
    ),
    Rule(
        "CM-AUTH-003", "high", "Authentication is skipped when no credential is configured (fails open)",
        "Refuse to start (or refuse every request) when the key or token is missing; never accept unauthenticated.",
        re.compile(rf"^\s*if\s+(?:not\s+{_SECRET_NAME}|{_SECRET_NAME}\s+is\s+None)\s*:\s*(?:#.*)?$", _I),
        extensions=PY, next_line=re.compile(r"^\s*return(?:\s+True)?\s*(?:#.*)?$"),
    ),
    Rule(
        "CM-AUTH-003", "high", "Authentication is skipped when no credential is configured (fails open)",
        "Refuse to start (or refuse every request) when the key or token is missing; never accept unauthenticated.",
        re.compile(
            # Python one-liner
            rf"^\s*if\s+(?:not\s+{_SECRET_NAME}|{_SECRET_NAME}\s+is\s+None)\s*:\s*return\s+True\s*(?:#.*)?$"
            # JS / TS
            rf"|if\s*\(\s*!\s*{_SECRET_NAME}\s*\)\s*\{{?\s*return\s+(?:next\(\)|true)"
            # Java / Kotlin / C#
            rf"|if\s*\([^)]*?{_SECRET_NAME}\s*(?:==\s*null|\.isEmpty\(\)|\.isBlank\(\)|\.isNullOrEmpty\(\)|\.isNullOrBlank\(\))"
            rf"[^{{;]*\)\s*\{{?\s*return\s+true\b"
            rf"|IsNullOrEmpty\(\s*{_SECRET_NAME}\s*\)\s*\)\s*\{{?\s*return\s+true\b"
            # Go
            rf"|if\s+{_SECRET_NAME}\s*==\s*\"\"\s*\{{\s*(?:return\s+true|next\.ServeHTTP)"
            # PHP
            rf"|if\s*\(\s*(?:!\s*|empty\(\s*)\${_SECRET_NAME}\s*\)?\s*\)\s*\{{?\s*return\s+true\b", _I),
        extensions=CODE,
    ),
    Rule(
        "CM-ID-001", "high", "Caller identity taken from a request header or body field instead of a verified credential",
        "Derive the caller only from the verified signature (Accepted.caller); never trust X-...-Id headers or body fields.",
        re.compile(
            r"(?:headers\.get\(\s*|headers\[\s*|getHeader\(\s*|header\(\s*|Header\(\s*alias\s*=\s*|Headers\[\s*"
            r"|Header\.Get\(\s*)"
            rf"['\"]x-(?:[\w-]*-)?(?:{_IDENTITY}(?:-id|-name)?|id)['\"]"
            rf"|\bx_[a-z_]*(?:_id|_{_IDENTITY})\s*:[^=\n]*=\s*Header\("
            rf"|\$_SERVER\[\s*['\"]HTTP_X_(?:\w+_)?(?:{_IDENTITY}|ID)(?:_ID)?['\"]", _I),
        extensions=CODE,
        unless=re.compile(r"request-id|correlation|trace|span-id|idempotency|forwarded|real-ip|session-id", _I),
    ),
    Rule(
        "CM-ID-001", "high", "Caller identity taken from a request header or body field instead of a verified credential",
        "Derive the caller only from the verified signature (Accepted.caller); never trust X-...-Id headers or body fields.",
        re.compile(r"(?:data|body|payload|json|request\.json|req\.body)\s*(?:\[\s*|\.get\(\s*)['\"]"
                   r"(?:service|caller|caller_id|service_id|source_service|from_service|sender)['\"]"
                   r"|req\.body\.(?:service|caller|callerId|serviceId|sender)\b"),
        extensions=CODE,
        # only where a request body is read: a config file's "service" key is not a caller
        file_requires=re.compile(r"request\.json|get_json|req\.body|await\s+request\.(?:read|body|text)\(|"
                                 r"\.json\(\)\s*$|php://input|@RequestBody|ReadFromJsonAsync"),
    ),
    Rule(
        "CM-SCHEMA-001", "medium", "Request body is read without a declared schema",
        "Declare the action with a JSON Schema in communication_contract.json and validate it (jcomm Receiver).",
        re.compile(r"(?:async\s+)?def\s+\w+\([^)]*\b\w+\s*:\s*(?:dict|Dict\[[^\]]*\]|Any)\s*[,)=]"
                   r"|await\s+request\.json\(\)|request\.get_json\(|JSON\.parse\(\s*req\.body"
                   r"|=\s*req\.body\s*;?\s*(?://.*)?$"),
        extensions=PY | JS, file_requires=_ROUTE_FILE,
        unless=re.compile(r"jcomm|validate\(|model_validate|\.parse\(|safeParse|ajv|Joi\b|celebrate"),
        # A file that runs every request through a jcomm Receiver validated the body already.
        file_unless=re.compile(r"from\s+jcomm\s+import[^\n]*\bReceiver\b|\.check\(\s*request\.method"),
    ),
    Rule(
        "CM-SCHEMA-001", "medium", "Request body is read without a declared schema",
        "Declare the action with a JSON Schema in communication_contract.json and validate it (jcomm Receiver).",
        re.compile(r"json_decode\(\s*file_get_contents\(\s*['\"]php://input"),
        extensions=PHP, unless=re.compile(r"validate|schema", _I),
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
        "CM-SIG-001", "medium", "Service call authenticated with a static Bearer token or API key header",
        "Sign service-to-service requests with jcomm (RFC 9421, one key per caller). Bearer stays for end-user tokens.",
        re.compile(r"['\"]?Authorization['\"]?\s*[:,]\s*(?:f?['\"`]Bearer\s|['\"]Bearer\s['\"]\s*\+)"
                   r"|\.header\(\s*\"Authorization\"\s*,\s*\"Bearer\s\"\s*\+"
                   r"|HttpHeaders\.Authorization\s*,\s*\"Bearer\s"
                   r"|AuthenticationHeaderValue\(\s*\"Bearer\""
                   r"|Header\.(?:Set|Add)\(\s*\"Authorization\"\s*,\s*\"Bearer\s"
                   r"|['\"]Authorization:\s*Bearer\s"
                   r"|['\"]x-api-key['\"]\s*(?::|,|=>)\s*[^)\s]", _I),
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
    "CM-DRIFT-001": "a vendored jcomm copy matches the Communication Contract runtime",
}
# Compose-file rules (scanner.scan_compose_file): published ports against listen.
COMPOSE_RULES = {
    "CM-PORT-001": "a published port is declared in listen",
    "CM-PORT-002": "a port is published no wider than its declared scope",
}
KNOWN_RULE_IDS = frozenset(RULES_BY_ID) | frozenset(CONTRACT_RULES) | frozenset(COMPOSE_RULES)
