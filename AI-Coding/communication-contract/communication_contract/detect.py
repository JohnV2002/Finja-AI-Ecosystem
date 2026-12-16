"""
======================================================================
                        Communication Contract
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  communication_contract / detect.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 0.2.0
  Description: Project detection: languages, HTTP servers and clients,
               contract presence and exemption.

  New in v0.2.0:
    - Framework hints for FastAPI, aiohttp, Flask, Express, Java/C# HTTP

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License.

======================================================================
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from .models import ProjectProfile

CONTRACT_FILE = "communication_contract.json"
LANGUAGES = {".py": "python", ".java": "java", ".kt": "kotlin", ".js": "javascript", ".mjs": "javascript",
             ".ts": "typescript", ".cs": "csharp"}
SERVERS = {
    "fastapi": re.compile(r"^\s*(?:from|import)\s+fastapi\b", re.MULTILINE),
    "aiohttp.web": re.compile(r"aiohttp\s+import\s+web\b|aiohttp\.web\b"),
    "flask": re.compile(r"^\s*(?:from|import)\s+flask\b", re.MULTILINE),
    "express": re.compile(r"require\(['\"]express['\"]\)|from\s+['\"]express['\"]"),
    "java-httpserver": re.compile(r"com\.sun\.net\.httpserver|io\.javalin|spark\.Spark"),
    "aspnet": re.compile(r"Microsoft\.AspNetCore"),
}
CLIENTS = {
    "httpx": re.compile(r"\bhttpx\.(?:Async)?Client\b|\bhttpx\.(?:get|post|put|patch|delete)\("),
    "requests": re.compile(r"\brequests\.(?:get|post|put|patch|delete|Session)\b"),
    "aiohttp.client": re.compile(r"aiohttp\.ClientSession\b"),
    "fetch": re.compile(r"\bfetch\(\s*['\"`]"),
    "java.net.http": re.compile(r"java\.net\.http\.HttpClient|HttpClient\.newBuilder"),
    "dotnet-httpclient": re.compile(r"\bnew\s+HttpClient\("),
}
SKIP = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build", "target", ".gradle",
        "site-packages", "vendor", "Library", "Temp", "obj", "bin"}
MAX_FILES = 4000


def _project_id(root: Path) -> str:
    for name in ("error_contract.json", "crypto_contract.json", "analytics_contract.json"):
        try:
            data = json.loads((root / name).read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError):
            continue
        project = data.get("project") if isinstance(data, dict) else None
        ident = (project or {}).get("id") if isinstance(project, dict) else data.get("project_id")
        if isinstance(ident, str) and ident.strip():
            return ident.strip()
    return root.name


def detect_project(path: str | Path) -> ProjectProfile:
    root = Path(path).expanduser().resolve()
    profile = ProjectProfile(root=str(root), project_id=_project_id(root))
    contract_path = root / CONTRACT_FILE
    if contract_path.is_file():
        profile.contract = True
        try:
            data = json.loads(contract_path.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError):
            data = {}
        if isinstance(data, dict) and data.get("exempt") is True:
            profile.exempt = True
            profile.exemption_reason = str(data.get("reason", "")).strip() or "no reason given"
            return profile
    languages: set[str] = set()
    servers: set[str] = set()
    clients: set[str] = set()
    seen = 0
    stack = [root]
    while stack and seen < MAX_FILES:
        current = stack.pop()
        try:
            entries = list(current.iterdir())
        except OSError:
            continue
        for entry in entries:
            if entry.is_dir():
                if entry.name not in SKIP and not entry.name.startswith(".") and not entry.is_symlink():
                    stack.append(entry)
                continue
            language = LANGUAGES.get(entry.suffix.lower())
            if language is None:
                continue
            seen += 1
            languages.add(language)
            try:
                text = entry.read_text(encoding="utf-8", errors="ignore")[:200_000]
            except OSError:
                continue
            servers.update(name for name, pattern in SERVERS.items() if pattern.search(text))
            clients.update(name for name, pattern in CLIENTS.items() if pattern.search(text))
    profile.languages = sorted(languages)
    profile.serves_http = sorted(servers)
    profile.calls_http = sorted(clients)
    return profile
