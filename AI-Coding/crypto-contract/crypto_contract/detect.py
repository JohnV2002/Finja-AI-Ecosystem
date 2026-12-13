"""
======================================================================
                           Crypto Contract
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  crypto_contract / detect.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 0.2.0
  Description: Detect languages, crypto libraries, data-store hints and env files.

  New in v0.1.0:
    - Project profile with exemption support (pyproject or crypto_contract.json)

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License.

======================================================================
"""

from __future__ import annotations

import json
import re
import tomllib
from collections import Counter
from pathlib import Path

from .models import ProjectProfile
from .scanner import SKIP_DIRS
from .secrets_scan import _is_env_file

CONTRACT_FILE = "crypto_contract.json"
LANGUAGES = {
    ".py": "python", ".js": "javascript", ".mjs": "javascript", ".cjs": "javascript", ".ts": "typescript",
    ".tsx": "typescript", ".jsx": "javascript", ".java": "java", ".kt": "kotlin", ".kts": "kotlin", ".cs": "csharp",
    ".go": "go", ".php": "php", ".rb": "ruby", ".rs": "rust", ".swift": "swift", ".dart": "dart", ".lua": "lua",
}
CRYPTO_LIBRARIES = {
    "jcrypto": re.compile(r"^\s*(?:from|import)\s+jcrypto\b", re.M),
    "cryptography": re.compile(r"^\s*(?:from|import)\s+cryptography\b", re.M),
    "pycryptodome": re.compile(r"^\s*(?:from|import)\s+Crypto(?:dome)?\b", re.M),
    "hashlib": re.compile(r"^\s*(?:from|import)\s+hashlib\b", re.M),
    "pynacl": re.compile(r"^\s*(?:from|import)\s+nacl\b", re.M),
    "bcrypt/argon2/passlib": re.compile(r"^\s*(?:from|import)\s+(?:bcrypt|argon2|passlib)\b", re.M),
    "pyjwt/jose": re.compile(r"^\s*(?:from|import)\s+(?:jwt|jose)\b", re.M),
    "node:crypto": re.compile(r"require\(\s*['\"](?:node:)?crypto['\"]\s*\)|from\s+['\"](?:node:)?crypto['\"]"),
    "jsonwebtoken": re.compile(r"['\"]jsonwebtoken['\"]"),
    "javax.crypto": re.compile(r"import\s+javax\.crypto\b|import\s+java\.security\b"),
    "System.Security.Cryptography": re.compile(r"using\s+System\.Security\.Cryptography\b"),
}
DATA_STORES = {
    "sqlite": re.compile(r"\bsqlite3\b|aiosqlite|better-sqlite3|\.sqlite\b|\.db['\"]"),
    "postgres": re.compile(r"psycopg|asyncpg|postgres(?:ql)?://|\bpg\b['\"]"),
    "mysql/mariadb": re.compile(r"pymysql|mysqlclient|mysql2?['\"]|mariadb"),
    "mongodb": re.compile(r"pymongo|motor\b|mongodb(?:\+srv)?://|mongoose"),
    "redis": re.compile(r"\bredis\b"),
    "json files": re.compile(r"json\.dump\(|writeFileSync\([^)]*\.json"),
}
MAX_FILES = 4000


def _exemption(root: Path) -> tuple[bool, str]:
    contract = root / CONTRACT_FILE
    if contract.is_file():
        try:
            data = json.loads(contract.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError):
            data = {}
        if isinstance(data, dict) and data.get("exempt") is True:
            return True, str(data.get("reason") or "")
    pyproject = root / "pyproject.toml"
    if pyproject.is_file():
        try:
            tool = tomllib.loads(pyproject.read_text(encoding="utf-8")).get("tool", {})
        except (OSError, tomllib.TOMLDecodeError):
            tool = {}
        section = tool.get("crypto-contract") or {}
        if section.get("exempt") is True:
            return True, str(section.get("reason") or "")
    return False, ""


def detect_project(path: str | Path) -> ProjectProfile:
    root = Path(path).expanduser().resolve()
    exempt, reason = _exemption(root)
    profile = ProjectProfile(root=str(root), project_id=re.sub(r"[^a-z0-9]+", "-", root.name.lower()).strip("-"),
                             contract=(root / CONTRACT_FILE).is_file(), exempt=exempt, exemption_reason=reason)
    if exempt:
        return profile
    languages: Counter[str] = Counter()
    libraries: set[str] = set()
    stores: set[str] = set()
    seen = 0
    stack = [root]
    while stack and seen < MAX_FILES:
        current = stack.pop()
        try:
            entries = sorted(current.iterdir(), key=lambda p: p.name)
        except OSError:
            continue
        for entry in entries:
            if entry.is_dir():
                if entry.name not in SKIP_DIRS and not entry.is_symlink():
                    stack.append(entry)
                continue
            rel = entry.relative_to(root).as_posix()
            if _is_env_file(entry):
                profile.env_files.append(rel)
            if entry.name in ("Dockerfile", "Containerfile") or "compose" in entry.name.lower():
                profile.docker = True
            if entry.suffix.lower() in (".db", ".sqlite", ".sqlite3"):
                stores.add("sqlite")
            language = LANGUAGES.get(entry.suffix.lower())
            if language is None:
                continue
            seen += 1
            languages[language] += 1
            try:
                text = entry.read_text(encoding="utf-8", errors="ignore")[:200_000]
            except OSError:
                continue
            libraries.update(name for name, pattern in CRYPTO_LIBRARIES.items() if pattern.search(text))
            stores.update(name for name, pattern in DATA_STORES.items() if pattern.search(text))
    profile.languages = [name for name, _ in languages.most_common()]
    profile.crypto_libraries = sorted(libraries)
    profile.data_store_hints = sorted(stores)
    profile.env_files.sort()
    return profile
