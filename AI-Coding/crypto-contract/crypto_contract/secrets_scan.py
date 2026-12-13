"""
======================================================================
                           Crypto Contract
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  crypto_contract / secrets_scan.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 0.2.0
  Description: Strength, reuse and hygiene audit of .env/compose secrets without printing values.

  New in v0.1.0:
    - Placeholder/common/weak detection, cross-project reuse via per-run HMAC, git and Docker hygiene

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License.

======================================================================
"""

from __future__ import annotations

import fnmatch
import hashlib
import hmac
import math
import os
import re
import subprocess
from collections import defaultdict
from collections.abc import Iterable, Iterator
from pathlib import Path
from urllib.parse import unquote, urlsplit

from .models import SecretFinding
from .scanner import SKIP_DIRS

# Values are only held in memory for the assessment. Reuse detection compares
# HMACs under a random key that exists for one run only; nothing is printed,
# stored or sent. Findings carry file, line, variable name, verdict and reason.

FAILING = frozenset({"weak", "placeholder", "reused", "hygiene"})
TEMPLATE_SUFFIXES = (".example", ".sample", ".template", ".dist", ".defaults", ".tmpl")
SECRET_NAME = re.compile(
    r"(?:^|_)(?:pass(?:word|wd|phrase)?|pwd|secret|token|api_?key|private_?key|client_secret|credentials?"
    r"|salt|pepper|signing_key|encryption_key|kek|dsn|database_url|db_url|redis_url|mongo(?:db)?_ur[il]"
    r"|webhook(?:_url)?|auth)(?:_|$)|_KEY$",
    re.IGNORECASE,
)
NOT_SECRET_NAME = re.compile(
    r"_(?:FILE|PATH|ENV|ENABLED|TTL|LENGTH|EXPIRES?|EXPIRY|ALGORITHM|ALG|NAME|HEADER|TYPE|ID|URL_PATH|ISSUER|SCOPES?"
    r"|DAYS|SECONDS|MINUTES|HOURS|MODE|PREFIX|CURRENT)$|^(?:AUTHOR|AUTHORITY)",
    re.IGNORECASE,
)
PLACEHOLDERS = frozenset({
    "changeme", "change_me", "change-me", "changethis", "password", "passwort", "secret", "admin", "root",
    "test", "testing", "example", "default", "dev", "development", "prod", "none", "null", "todo", "tbd",
    "placeholder", "dummy", "fake", "token", "apikey", "api_key", "your_token", "your_password", "replace_me",
})
PLACEHOLDER_PREFIXES = (
    "your_", "your-", "change", "replace", "insert", "enter_", "put_",
    "dein_", "deine_", "dein-", "deine-", "mein_", "meine_", "ihr_", "hier_",  # German templates
)
TEMPLATE_WORDS = frozenset({
    "your", "my", "the", "here", "enter", "put", "insert", "add", "set", "value", "client", "secret", "id",
    "key", "token", "api", "app", "password", "spotify", "discord", "bot", "user", "name",
    "dein", "deine", "mein", "meine", "ihr", "hier", "geheim", "passwort",
})
COMMON = frozenset({
    "123456", "1234567", "12345678", "123456789", "1234567890", "qwerty", "qwertz", "qwerty123", "qwertz123",
    "abc123", "letmein", "welcome", "welcome1", "iloveyou", "monkey", "dragon", "master", "sunshine",
    "princess", "football", "baseball", "shadow", "superman", "trustno1", "passw0rd", "p@ssw0rd", "p@ssword",
    "password1", "password123", "admin123", "admin1234", "root123", "toor", "hallo", "hallo123", "geheim",
    "geheim123", "passwort123", "schalke04", "000000", "111111", "121212", "654321", "666666", "696969",
    "7777777", "987654321", "asdfgh", "asdfghjkl", "yxcvbnm", "zxcvbnm", "secret123", "test123", "test1234",
    "changeme123", "postgres", "mysql", "mariadb", "redis", "mongo", "user", "guest", "default123",
})
WORD_NUMBER = re.compile(r"^[A-Za-z]{3,}[\d]{0,4}[!?.#*_-]{0,2}$")
LINE = re.compile(r"^\s*(?:export\s+)?(?:-\s*)?([A-Za-z_][A-Za-z0-9_.]*)\s*(?:=|:)\s*(.*)$")


def _unquote(raw: str) -> str:
    value = raw.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
        return value[1:-1]
    return re.split(r"\s+#", value, maxsplit=1)[0].strip()


def estimated_bits(value: str) -> float:
    charset = 0
    charset += 26 if re.search(r"[a-z]", value) else 0
    charset += 26 if re.search(r"[A-Z]", value) else 0
    charset += 10 if re.search(r"\d", value) else 0
    charset += 33 if re.search(r"[^A-Za-z0-9]", value) else 0
    if charset == 0:
        return 0.0
    distinct = len(set(value))
    effective = min(len(value), distinct * 2)  # long repeats like "aaaaaaaaaa" earn little
    return effective * math.log2(charset)


def assess(value: str) -> tuple[str, str]:
    """Return (verdict, reason) for one secret value. Never includes the value."""
    if value == "":
        return "empty", "no value set"
    lowered = value.lower()
    if (lowered in PLACEHOLDERS or re.fullmatch(r"x{3,}|\*{3,}|<[^>]*>|\$\{[^}]*\}|\{\{[^}]*\}\}", lowered)
            or lowered.startswith(PLACEHOLDER_PREFIXES)):
        return "placeholder", "placeholder or template value"
    words = [w for w in re.split(r"[_\-\s.]+", lowered) if w]
    if len(words) >= 2 and all(w in TEMPLATE_WORDS for w in words):
        return "placeholder", "made only of template words"
    if lowered in COMMON or lowered.rstrip("!.?") in COMMON:
        return "weak", "appears in common-password lists"
    if len(value) < 12:
        return "weak", "shorter than 12 characters"
    if WORD_NUMBER.match(value) and len(value) < 20:
        return "weak", "word plus number pattern"
    bits = estimated_bits(value)
    if bits < 60:
        return "weak", "estimated strength below 60 bits"
    if bits < 80:
        return "ok", "acceptable for now; rotate to a generated value (>= 128 bits)"
    return "ok", "strong"


def _is_env_file(path: Path) -> bool:
    name = path.name
    if name.lower().endswith(TEMPLATE_SUFFIXES):
        return False
    return name == ".env" or name.startswith(".env.") or name.endswith(".env")


def _is_compose(path: Path) -> bool:
    name = path.name.lower()
    return name.endswith((".yml", ".yaml")) and ("compose" in name)


def iter_secret_files(root: Path) -> Iterator[Path]:
    stack = [root]
    while stack:
        current = stack.pop()
        try:
            entries = sorted(current.iterdir(), key=lambda p: p.name)
        except OSError:
            continue
        for entry in entries:
            if entry.is_dir():
                if entry.name not in SKIP_DIRS and not entry.is_symlink():
                    stack.append(entry)
            elif _is_env_file(entry) or _is_compose(entry):
                yield entry


def _secret_values(name: str, value: str) -> Iterator[tuple[str, str]]:
    """Yield (label, secret) pairs: URL passwords are checked whatever the variable is called."""
    if "://" in value:
        try:
            parts = urlsplit(value)
        except ValueError:
            parts = None
        if parts is not None and parts.password:
            yield f"{name} (URL password)", unquote(parts.password)
            return
        if parts is not None and parts.scheme:
            return  # a plain URL is not a secret by itself
    if SECRET_NAME.search(name) and not NOT_SECRET_NAME.search(name):
        yield name, value


def _git(args: list[str], cwd: Path) -> subprocess.CompletedProcess[str] | None:
    try:
        return subprocess.run(["git", "-c", "safe.directory=*", *args], cwd=cwd, capture_output=True,
                              text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None


def _docker_context(path: Path, root: Path) -> Path | None:
    """Nearest folder at or above the env file (within the project) that holds a Dockerfile."""
    current = path.parent
    while True:
        if (current / "Dockerfile").is_file() or (current / "Containerfile").is_file():
            return current
        if current == root or root not in current.parents:
            return None
        current = current.parent


def _hygiene(path: Path, root: Path) -> list[SecretFinding]:
    rel = path.relative_to(root).as_posix()
    if not _is_env_file(path):
        return []
    shown = f"{root.name}/{rel}"
    findings: list[SecretFinding] = []
    inside = _git(["rev-parse", "--is-inside-work-tree"], path.parent)
    if inside is not None and inside.returncode == 0 and inside.stdout.strip() == "true":
        tracked = _git(["ls-files", "--error-unmatch", path.name], path.parent)
        if tracked is not None and tracked.returncode == 0:
            findings.append(SecretFinding(shown, 0, "-", "hygiene",
                                          "env file is tracked by git: remove it from the index and rotate values"))
        else:
            ignored = _git(["check-ignore", "-q", path.name], path.parent)
            if ignored is not None and ignored.returncode == 1:
                findings.append(SecretFinding(shown, 0, "-", "hygiene", "env file is not covered by .gitignore"))
    context = _docker_context(path, root)
    if context is not None:
        in_context = path.relative_to(context).as_posix()
        dockerignore = context / ".dockerignore"
        patterns: list[str] = []
        if dockerignore.is_file():
            for raw in dockerignore.read_text(encoding="utf-8", errors="ignore").splitlines():
                line = raw.strip()
                if line and not line.startswith(("#", "!")):
                    patterns.append(line.lstrip("/").rstrip("/"))
        covered = any(fnmatch.fnmatch(in_context, p) or fnmatch.fnmatch(path.name, p.removeprefix("**/"))
                      or in_context.startswith(p + "/") for p in patterns)
        if not covered:
            findings.append(SecretFinding(shown, 0, "-", "hygiene",
                                          "not excluded in .dockerignore: COPY . would bake it into images"))
    return findings


def scan_secrets(roots: Iterable[str | Path]) -> list[SecretFinding]:
    run_key = os.urandom(32)
    findings: list[SecretFinding] = []
    seen: dict[bytes, set[str]] = defaultdict(set)  # value HMAC -> project roots
    places: dict[bytes, list[SecretFinding]] = defaultdict(list)
    for root_value in roots:
        root = Path(root_value).expanduser().resolve()
        for path in iter_secret_files(root):
            findings.extend(_hygiene(path, root))
            try:
                lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
            except OSError:
                continue
            rel = path.relative_to(root).as_posix()
            label_root = root.name
            for number, raw in enumerate(lines, start=1):
                if raw.lstrip().startswith("#"):
                    continue
                match = LINE.match(raw)
                if not match:
                    continue
                name, value = match.group(1), _unquote(match.group(2))
                if value.startswith(("${", "$(")) or (value.startswith("$") and _is_compose(path)):
                    continue  # compose substitution: the value lives in the env file
                for label, secret in _secret_values(name, value):
                    verdict, reason = assess(secret)
                    finding = SecretFinding(f"{label_root}/{rel}", number, label, verdict, reason)
                    findings.append(finding)
                    if verdict in ("ok", "weak") and secret:
                        tag = hmac.new(run_key, secret.encode("utf-8"), hashlib.sha256).digest()
                        seen[tag].add(str(root))
                        places[tag].append(finding)
    for tag, projects in seen.items():
        if len(projects) > 1:
            for finding in places[tag]:
                finding.verdict = "reused"
                finding.reason = f"same value is used in {len(projects)} projects"
    return findings
