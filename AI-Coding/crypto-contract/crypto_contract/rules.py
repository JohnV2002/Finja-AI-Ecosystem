"""
======================================================================
                           Crypto Contract
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  crypto_contract / rules.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 0.7.0
  Description: Language-neutral scanner rules for the pq-hybrid-2026 profile.

  New in v0.1.0:
    - TLS, cipher, hash, randomness, secret, JWT, password, PQ and logging rules

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License.

======================================================================
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

from .models import Rule

CODE = frozenset({
    ".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".java", ".kt", ".kts", ".cs", ".go",
    ".php", ".rb", ".rs", ".swift", ".dart", ".lua", ".sh", ".bash", ".ps1", ".psm1", ".bat", ".cmd",
})
CONFIG = frozenset({
    ".yml", ".yaml", ".toml", ".ini", ".conf", ".cfg", ".properties", ".xml", ".json", ".tf", ".pem", ".key",
})
SCANNED = CODE | CONFIG
SCANNED_NAMES = frozenset({"Dockerfile", "Containerfile", "Makefile", "nginx.conf"})

_I = re.IGNORECASE
_SECRET_WORDS = re.compile(
    r"token|secret|passw|pwd|api_?key|salt|nonce|\biv\b|otp|session|csrf|auth|invite|reset|verif|\bkey\b", _I)
_NONSECURITY = re.compile(r"usedforsecurity\s*=\s*False|crypto-contract:\s*non-security", _I)


@dataclass(frozen=True)
class Extra:
    """Additional per-rule checks the scanner applies after the pattern matched."""

    also: re.Pattern[str] | None = None  # the line must ALSO match this
    value_group: str | None = None  # named group that must look like a real secret
    max_number: int | None = None  # named group 'n' must be below this to be a finding
    check: Callable[[str], bool] | None = None  # final line-level predicate


EXTRA: dict[str, Extra] = {}


def _rule(rule_id: str, severity: str, title: str, fix: str, pattern: str, *, flags: int = 0,
          extensions: frozenset[str] | None = None, unless: str | None = None, redact: bool = False,
          extra: Extra | None = None) -> Rule:
    if extra is not None:
        EXTRA[rule_id] = extra
    return Rule(
        id=rule_id, severity=severity, title=title, fix=fix, pattern=re.compile(pattern, flags),
        extensions=extensions, unless=re.compile(unless, _I) if unless else None, redact=redact,
    )


RULES: tuple[Rule, ...] = (
    _rule("CC-TLS-001", "critical", "TLS certificate verification disabled",
          "Keep verification on; pin a private CA via the trust tier PKI instead of disabling checks.",
          r"verify\s*=\s*False|rejectUnauthorized\s*[:=]\s*false|InsecureSkipVerify\s*:\s*true"
          r"|_create_unverified_context|\bCERT_NONE\b|check_hostname\s*=\s*False"
          r"|NODE_TLS_REJECT_UNAUTHORIZED\s*[=:]\s*['\"]?0|ServerCertificateValidationCallback\s*\+?=.*=>\s*true"
          r"|(?:curl|wget)\b[^\n]*\s(?:-k|--insecure|--no-check-certificate)(?:\s|$)"),
    _rule("CC-TLS-002", "high", "Outdated TLS/SSL protocol version",
          "Require TLS 1.3 (TLS 1.2 only where a peer cannot do 1.3) with X25519MLKEM768 key exchange.",
          r"PROTOCOL_(?:SSLv2|SSLv3|TLSv1(?:_1)?)\b|\bTLSv1_(?:1_)?method\b|\bSSLv3_method\b|VersionTLS1[01]\b"
          r"|minVersion\s*[:=]\s*['\"]TLSv1(?:\.1)?['\"]|ssl_protocols[^;\n]*\b(?:SSLv3|TLSv1(?:\.1)?)(?:\s|;)"
          r"|TLSVersion\.(?:TLSv1|TLSv1_1|SSLv3)\b|SslProtocols\.(?:Ssl3|Tls|Tls11)\b"),
    _rule("CC-CIPH-001", "critical", "Broken cipher (DES, 3DES, RC4, RC2, Blowfish, CAST5, IDEA)",
          "Use jcrypto.encrypt (AES-256-GCM envelope).",
          r"\b(?:DES3?|TripleDES|ARC4|RC4|ARC2|RC2|Blowfish)\.new\(|algorithms\.(?:TripleDES|ARC4|Blowfish|CAST5|IDEA)\b"
          r"|Cipher\.getInstance\(\s*\"(?:DES|DESede|RC4|RC2|Blowfish)|createCipheriv?\(\s*['\"](?:des|rc4|rc2|bf|blowfish)"
          r"|\bdes-ede3?(?:-cbc)?\b|\b(?:TripleDES|DES|RC2)CryptoServiceProvider\b",
          flags=_I, extensions=CODE),
    _rule("CC-CIPH-002", "critical", "ECB mode",
          "ECB leaks patterns. Use jcrypto.encrypt (AES-256-GCM).",
          r"MODE_ECB|modes\.ECB\b|/ECB/|-ecb['\"]|\bCipherMode\.ECB\b|Cipher\.getInstance\(\s*\"AES\"\s*\)",
          extensions=CODE),
    _rule("CC-CIPH-003", "high", "Static or zero IV/nonce",
          "Never reuse an IV/nonce. jcrypto draws a fresh nonce and data key per message.",
          r"\b(?:iv|nonce|init_vector|initialization_vector)(?:_?bytes)?\s*[:=]\s*"
          r"(?:b?['\"][^'\"]*['\"]|bytes\(\s*\d+\s*\)|\[\s*0\s*(?:,\s*0\s*)+\]|new\s+byte\[\s*\d+\s*\]"
          r"|Buffer\.alloc\(\s*\d+\s*(?:,\s*0\s*)?\))|IvParameterSpec\(\s*new\s+byte\[",
          flags=_I, extensions=CODE),
    _rule("CC-CIPH-004", "medium", "Unauthenticated cipher mode (CBC, CTR, CFB, OFB)",
          "Use an AEAD mode. jcrypto.encrypt authenticates every byte (AES-256-GCM).",
          r"MODE_(?:CBC|CTR|CFB|OFB)\b|modes\.(?:CBC|CTR|CFB|OFB)\(|/(?:CBC|CTR|CFB|OFB)/"
          r"|aes-\d{3}-(?:cbc|ctr|cfb|ofb)\b|CipherMode\.(?:CBC|CFB|OFB)\b",
          flags=_I, extensions=CODE),
    _rule("CC-HASH-002", "high", "MD5/SHA-1 in a security context",
          "Use jcrypto.mac (HMAC-SHA-384), jcrypto.mac.digest (SHA-384) or jcrypto.hash_password.",
          r"hashlib\.(?:md5|sha1)\(|hashlib\.new\(\s*['\"](?:md5|sha1)['\"]|createHash\(\s*['\"](?:md5|sha1)['\"]"
          r"|MessageDigest\.getInstance\(\s*\"(?:MD5|SHA-?1)\"|\b(?:MD5|SHA1)(?:CryptoServiceProvider|Managed)?\.Create\(\)"
          r"|\b(?:md5|sha1)\.New\(|\bhmac\.new\([^\n]*(?:md5|sha1)\b|HmacSHA1\b|HMACSHA1\b",
          extensions=CODE, unless=_NONSECURITY.pattern, extra=Extra(also=_SECRET_WORDS)),
    _rule("CC-HASH-001", "medium", "MD5/SHA-1 used",
          "If this is not security relevant mark it (Python: usedforsecurity=False, else "
          "'crypto-contract: non-security <reason>'); otherwise use SHA-384 via jcrypto.mac.digest.",
          r"hashlib\.(?:md5|sha1)\(|hashlib\.new\(\s*['\"](?:md5|sha1)['\"]|createHash\(\s*['\"](?:md5|sha1)['\"]"
          r"|MessageDigest\.getInstance\(\s*\"(?:MD5|SHA-?1)\"|\b(?:MD5|SHA1)(?:CryptoServiceProvider|Managed)?\.Create\(\)"
          r"|\b(?:md5|sha1)\.New\(",
          extensions=CODE, unless=_NONSECURITY.pattern + "|" + _SECRET_WORDS.pattern),
    _rule("CC-RAND-001", "high", "Non-cryptographic random generator for a secret value",
          "Use jcrypto.tokens (OS CSPRNG) or secrets / crypto.randomBytes / SecureRandom.",
          r"\brandom\.(?:random|randint|randrange|choice|choices|sample|getrandbits|randbytes|shuffle)\("
          r"|Math\.random\(\)|\bnew\s+Random\(|\bmt_rand\(|\brand\(\)|\brand\.(?:Intn|Int63|Int|Read)\(",
          extensions=CODE, extra=Extra(also=_SECRET_WORDS)),
    _rule("CC-KEY-001", "critical", "Private key material committed",
          "Move the key into the trust tier key server and rotate it; it is compromised once committed.",
          r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |ENCRYPTED |PGP )?PRIVATE KEY(?: BLOCK)?-----", redact=True),
    _rule("CC-KEY-002", "critical", "Hard-coded secret",
          "Load it at runtime (trust tier, transitional: environment) and rotate the leaked value.",
          r"""\b[\w.-]*(?:password|passwd|pwd|secret|api_?key|apikey|access_?key|auth_?token|token|private_?key"""
          r"""|client_secret|webhook_secret)[\w-]*['"]?\s*(?:=|:|=>|:=)\s*[rbuf]?['"](?P<v>[^'"\s]{8,})['"]""",
          flags=_I, unless=r"os\.environ|getenv|process\.env|\$\{|\{\{|<[^>]+>|example|placeholder|changeme"
          r"|your[_-]|xxx|\*\*\*|dummy|sample|fake|redacted|https?://",
          redact=True, extra=Extra(value_group="v")),
    _rule("CC-KEY-003", "critical", "Provider token in source",
          "Revoke the token at the provider now, then load the new one at runtime.",
          r"\bAKIA[0-9A-Z]{16}\b|\bgh[pousr]_[A-Za-z0-9]{36,}\b|\bgithub_pat_[A-Za-z0-9_]{60,}\b"
          r"|\bxox[abprs]-[A-Za-z0-9-]{10,}\b|\bsk-(?:ant-|proj-)?[A-Za-z0-9_-]{32,}\b"
          r"|\b[MNO][A-Za-z\d_-]{23,25}\.[A-Za-z\d_-]{6}\.[A-Za-z\d_-]{27,38}\b|\bAIza[0-9A-Za-z_-]{35}\b"
          r"|\bglpat-[A-Za-z0-9_-]{20}\b|\bhf_[A-Za-z0-9]{34,}\b"
          r"|discord(?:app)?\.com/api/webhooks/\d+/[A-Za-z0-9_-]{30,}",
          redact=True),
    _rule("CC-KEY-004", "critical", "Credentials embedded in a URL",
          "Pass credentials separately at runtime; rotate the leaked password.",
          r"\b[a-z][a-z0-9+.-]*://[^\s/:@'\"]+:(?P<v>[^\s@'\"/]{3,})@",
          flags=_I, unless=r"\$\{|\{\{|:\*+@|:<|:password@|:pass@|:xxx|:changeme@|example|:user@|:secret@",
          redact=True, extra=Extra(value_group="v")),
    _rule("CC-JWT-001", "critical", "JWT verification disabled or 'none' algorithm",
          "Verify signatures with an explicit algorithm allowlist; never accept 'none'.",
          r"""algorithms\s*[=:]\s*\[?\s*['"]none['"]|['"]alg['"]\s*:\s*['"]none['"]"""
          r"""|verify_signature['"]?\s*:\s*False|jwt\.decode\([^)\n]*verify\s*=\s*False|ignoreExpiration\s*:\s*true""",
          flags=_I, extensions=CODE),
    _rule("CC-PWD-001", "high", "Password hashed with a fast hash",
          "Use jcrypto.hash_password (Argon2id) and migrate on next login via needs_rehash.",
          r"(?:md5|sha1|sha224|sha256|sha384|sha512|sha3_\d+|blake2[bs])\s*\([^)\n]*(?:passw|pwd)"
          r"|createHash\(\s*['\"]\w+['\"]\s*\)\s*\.update\([^)\n]*(?:passw|pwd)",
          flags=_I, extensions=CODE),
    _rule("CC-PWD-002", "medium", "PBKDF2 with too few iterations",
          "Prefer jcrypto.hash_password (Argon2id); PBKDF2-HMAC-SHA256 needs at least 600000 iterations.",
          r"pbkdf2\w*\([^\n]*?\b(?P<n>\d{3,7})\b", flags=_I, extensions=CODE,
          extra=Extra(max_number=600_000)),
    _rule("CC-RSA-001", "high", "RSA key below 3072 bits",
          "Use jcrypto.SigningKey / jcrypto.seal (post-quantum hybrid); classical RSA needs >= 3072 bits.",
          r"(?:key_size|keysize|modulusLength)\s*[=:]\s*(?:512|768|1024|1536|2048)\b"
          r"|RSA\.generate\(\s*(?:512|1024|2048)\b|\.initialize\(\s*(?:512|1024|2048)\s*\)",
          flags=_I, extensions=CODE),
    _rule("CC-PQ-001", "medium", "Classical public-key crypto without post-quantum hybrid",
          "Seal with jcrypto.seal (X25519 + ML-KEM-768) and sign with jcrypto.SigningKey (Ed25519 + ML-DSA-65).",
          r"rsa\.generate_private_key|ec\.generate_private_key|\bECDH\b|X25519PrivateKey\.generate"
          r"|generateKeyPair(?:Sync)?\(\s*['\"](?:rsa|ec|x25519|ed25519)|KeyPairGenerator\.getInstance\(\s*\"(?:RSA|EC|DH)\""
          r"|\bRSA\.generate\(|\bECC\.generate\(|\bcreateECDH\(|nacl\.public\.PrivateKey\.generate|dh\.generate_parameters",
          extensions=CODE),
    _rule("CC-CMP-001", "medium", "Secret compared without constant-time comparison",
          "Use hmac.compare_digest / crypto.timingSafeEqual / jcrypto.mac.verify_mac.",
          r"\b\w*(?:signature|hmac|digest|secret|api_key|password_hash)\w*\s*(?:===|!==|==|!=)\s*\w",
          flags=_I, extensions=CODE,
          unless=r"compare_digest|timingSafeEqual|ConstantTimeCompare|MessageDigest\.isEqual|FixedTimeEquals"
          r"|\bNone\b|\bnull\b|undefined|\blen\(|\.length|[!=]=\s*0\b|_type\b|_kind\b|_mode\b|_name\b|_id\b"
          r"|[!=]==?\s*['\"][\w./-]{0,24}['\"]|\btrue\b|\bfalse\b|True|False"),
    _rule("CC-LOG-001", "medium", "Secret may be written to output or logs",
          "Log only key names, fingerprints or 'set/unset', never secret values.",
          r"\b(?:print|console\.(?:log|info|debug|warn|error)|log(?:ger|ging)?\.(?:debug|info|warning|warn|error|exception|critical)"
          r"|System\.out\.println|fmt\.Print\w*|Log\.[dviwe])\s*\([^\n]*\b(?:password|passwd|secret|api_?key|token|private_?key|authorization)\b",
          flags=_I, extensions=CODE,
          unless=r"\*\*\*|redact|mask|\[hidden\]|len\(|_count|token_?id|\bmissing\b|not set|\bunset\b"
          r"|invalid|expired|required",
          extra=Extra(check=lambda line: logs_secret_value(line))),  # resolved at call time
)

RULES_BY_ID = {rule.id: rule for rule in RULES}


_STRING = re.compile(r"""(?P<q>['"`])(?:\\.|(?!(?P=q)).)*(?P=q)""")
_LOG_WORDS = re.compile(r"\b(?:password|passwd|secret|api_?key|token|private_?key|authorization)\b", _I)


def logs_secret_value(line: str) -> bool:
    """True when a secret word is used as a value, not only mentioned in message text.

    String literals are dropped except for interpolations ({password}, ${token}),
    so ``log.info("password reset requested")`` stays quiet.
    """
    def keep_interpolations(match: re.Match[str]) -> str:
        return " " + " ".join(re.findall(r"\{([^{}]*)\}", match.group(0))) + " "

    call = line[line.find("("):] if "(" in line else line
    return bool(_LOG_WORDS.search(_STRING.sub(keep_interpolations, call)))


def looks_secret(value: str) -> bool:
    """Filter identifier-like values (``"access_token"``) out of CC-KEY-002/004."""
    if len(value) < 8:
        return False
    if re.fullmatch(r"[a-z]+(?:[_.-][a-z]+)*", value) or re.fullmatch(r"[A-Z]+(?:_[A-Z]+)*", value):
        return False  # snake_case / CONSTANT identifiers, dotted names
    if re.fullmatch(r"[a-z]+(?:[A-Z][a-z]+)+", value):
        return False  # camelCase identifier
    classes = sum(bool(re.search(p, value)) for p in (r"[a-z]", r"[A-Z]", r"\d", r"[^A-Za-z0-9]"))
    return classes >= 2 and len(set(value)) >= 6
