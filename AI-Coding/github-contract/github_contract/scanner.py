"""
======================================================================
                         GitHub Contract
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  github-contract / scanner
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 1.4.1
  Description: Scan for missing headers, version drift, secret leaks, README gaps.

  New in v1.4.0:
    - Leak rules from rules.py (provider tokens, URL credentials, env
      secrets, LAN addresses and host names), committed .env files
    - github_contract.json exclusions/exceptions and inline allows
    - Package manifest versions, Kotlin/Gradle and more file types
    - UTF-16 text, unreadable and oversized files reported, not hidden
    - README: license, support and version in the title checked exactly
    - only= limits findings to changed files (gate)

  New in v1.2.0:
    - Skip binary files (extension list + NUL byte) and .gitignore'd files (git ls-files)

  New in v1.1.0:
    - Made diagnostics target-project neutral

  New in v1.0.1:
    - Detect absolute PC paths in docs without flagging public /users/ URLs
    - Cover Finja source/config types and skip generated contract state

  New in v1.0.0:
    - Header presence per source type
    - Module-wide version equality (MAJOR.FEATURES.BUGS)
    - Secret / private-path leak heuristics
    - README license/support block checks

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License.

======================================================================
"""

from __future__ import annotations

import functools
import re
import subprocess
from pathlib import Path

from .config import CONFIG_FILE, apply_exceptions, excluded, inline_allowed, load_config
from .detect import SKIP, detect_module
from .headers import extract_version, has_ecosystem_header
from .manifests import MANIFEST_NAMES, manifest_version
from .models import Finding, ModuleProfile, SEVERITY_ORDER
from .rules import path_hit, secret_hits

SOURCE_SUFFIX = {
    ".py", ".bat", ".cmd", ".html", ".htm", ".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".ps1", ".psm1",
    ".sh", ".css", ".scss", ".sass", ".less", ".php", ".c", ".cc", ".cpp", ".h", ".hpp", ".java", ".kt",
    ".kts", ".gradle", ".cs", ".go", ".rs", ".swift", ".dart", ".rb", ".lua", ".gd", ".sql", ".vue",
    ".svelte", ".yml", ".yaml", ".toml", ".properties", ".svg",
}
SOURCE_NAMES = {"dockerfile", "makefile"}

# Data, lock and generated files never carry a header.
SKIP_NAMES = {"package-lock.json", "yarn.lock", "shape_template.json", "gradle-wrapper.properties"}

# Binary assets are never read as text: random bytes "contain" drive-letter paths.
BINARY_SUFFIX = {
    ".png", ".jpg", ".jpeg", ".webp", ".gif", ".ico", ".bmp", ".tif", ".tiff",
    ".avif", ".heic", ".psd", ".woff", ".woff2", ".ttf", ".otf", ".eot",
    ".exe", ".dll", ".so", ".dylib", ".bin", ".msi", ".zip", ".7z", ".rar",
    ".gz", ".tgz", ".bz2", ".xz", ".tar", ".jar", ".pdf", ".mp3", ".mp4",
    ".wav", ".ogg", ".flac", ".m4a", ".webm", ".mov", ".avi", ".mkv",
    ".sqlite", ".sqlite3", ".db", ".pyc", ".pyd", ".class", ".wasm", ".blend",
}
NUL_SNIFF_BYTES = 8192
MAX_TEXT_BYTES = 5_000_000
# .env files hold real values; templates are fine.
ENV_FILE = re.compile(r"^\.env(?:\.(?!example$|sample$|template$|dist$)[\w.-]+)?$", re.IGNORECASE)
PATH_MESSAGES = {
    "private_path": "Private machine path (drive, UNC share or home directory)",
    "lan_address": "Private LAN / VPN address",
    "lan_host": "LAN host name (.lan, .local, .internal, .home.arpa)",
}


def scan_module(
    root: str | Path,
    *,
    expected_version: str = "",
    profile: ModuleProfile | None = None,
    require_headers: bool | None = None,
    only: list[str] | None = None,
) -> tuple[ModuleProfile, list[Finding]]:
    """Scan a module. ``only`` (project-relative paths) keeps findings for those files plus module-wide ones."""
    root_p = Path(root).expanduser().resolve()
    profile = profile or detect_module(root_p)
    config = load_config(root_p)
    findings: list[Finding] = list(config.problems)
    github_mode = _github_mode(profile, require_headers)
    target_ver = (expected_version or profile.declared_version or "").strip()

    candidates, source = _list_files(Path(root).expanduser(), root_p)
    profile.signals.append(f"files:{source}")
    texts = _collect_texts(root_p, candidates, source, config, profile, findings)

    versions_in_files: dict[str, list[tuple[str, int]]] = {}
    manifest_versions: list[tuple[str, int, str]] = []
    for path, rel, text in texts:
        findings.extend(_check_file(path, rel, text, profile, github_mode, versions_in_files, manifest_versions))

    if target_ver:
        findings.extend(_drift_findings(texts, versions_in_files, manifest_versions, target_ver, github_mode))
    elif github_mode:
        findings.extend(_inconsistency_findings(versions_in_files, manifest_versions))
    profile.versions_found = {k: len(v) for k, v in versions_in_files.items()}
    if target_ver:
        profile.declared_version = target_ver

    findings = apply_exceptions(findings, config)
    if only is not None:
        keep = {p.replace("\\", "/") for p in only}
        findings = [f for f in findings if f.path in keep or f.path in (".", CONFIG_FILE)]
    findings.sort(key=lambda f: (SEVERITY_ORDER.get(f.severity, 99), f.path, f.line))
    return profile, findings


def _github_mode(profile: ModuleProfile, require_headers: bool | None) -> bool:
    """Whether headers are mandatory: git / GitHub modules, or an ecosystem module with a README."""
    if require_headers is not None:
        return require_headers
    return profile.is_git or profile.is_githubish or "readme" in profile.signals


def _collect_texts(root: Path, candidates: list[Path], source: str, config, profile: ModuleProfile,
                   findings: list[Finding]) -> list[tuple[Path, str, str]]:
    """Readable text files; committed .env files, unreadable and oversized files become findings."""
    texts: list[tuple[Path, str, str]] = []
    skipped_binary = 0
    for path in candidates:
        rel = _rel(root, path)
        if excluded(rel, config):
            continue
        if source == "git" and ENV_FILE.match(path.name):
            findings.append(Finding("env_file_committed", "critical", rel, 0,
                                    "Env file is tracked or not covered by .gitignore",
                                    "Add it to .gitignore, untrack it (git rm --cached) and rotate its values; "
                                    "commit a .env.example with placeholders instead."))
        text, problem = _read_text(path)
        if problem == "binary":
            skipped_binary += 1
        elif problem:
            findings.append(_unchecked_file(rel, problem))
        else:
            texts.append((path, rel, text))
    if skipped_binary:
        profile.notes.append(f"Skipped {skipped_binary} binary file(s) (extension or NUL byte).")
    if source == "git":
        profile.notes.append("File list from git ls-files: .gitignore'd files are not scanned.")
    return texts


def _unchecked_file(rel: str, problem: str) -> Finding:
    message = ("File could not be read as text, so it was not checked for leaks" if problem == "unreadable_file"
               else f"File is larger than {MAX_TEXT_BYTES // 1_000_000} MB and was not checked")
    return Finding(problem, "medium", rel, 0, message,
                   "Exclude it in github_contract.json with a reason, or fix the encoding.")


def _check_file(path: Path, rel: str, text: str, profile: ModuleProfile, github_mode: bool,
                versions_in_files: dict[str, list[tuple[str, int]]],
                manifest_versions: list[tuple[str, int, str]]) -> list[Finding]:
    """Leaks, README, manifest version and header of one file; records versions as it goes."""
    out = _scan_lines(rel, text)
    name = path.name.lower()
    if name == "readme.md":
        out.extend(_scan_readme(rel, text, github_mode))
    if name in MANIFEST_NAMES:
        declared = manifest_version(path, text)
        if declared:
            manifest_versions.append((rel, declared[1], declared[0]))
    if not _is_source(path) or name in SKIP_NAMES:
        return out
    if github_mode and not has_ecosystem_header(text, path):
        out.append(Finding(
            "missing_header", "high" if profile.is_githubish or profile.is_git else "medium", rel, 1,
            "Missing ecosystem file header (Project/Author/Version/Copyright)",
            "Add banner header (github-contract header --kind ...); Version MUST match the module version"))
    ver = extract_version(text)
    if ver:
        versions_in_files.setdefault(ver, []).append((rel, 1))
    return out


def _drift_findings(texts, versions_in_files, manifest_versions, target_ver: str,
                    github_mode: bool) -> list[Finding]:
    out: list[Finding] = []
    for ver, files in versions_in_files.items():
        if ver == target_ver:
            continue
        out.extend(Finding(
            "version_drift", "critical", rel, line,
            f"File Version {ver} != module version {target_ver} "
            "(scheme: MAJOR.FEATURES.BUGS — same in EVERY module file)",
            f"Set Version: {target_ver} in this file. Changelog/New-in lines may differ per file.")
            for rel, line in files[:30])
    out.extend(Finding("manifest_version_drift", "critical", rel, line,
                       f"Package version {ver} != module version {target_ver}",
                       f"Set the package version to {target_ver} together with the file headers.")
               for rel, line, ver in manifest_versions if ver != target_ver)
    if github_mode and versions_in_files:
        out.extend(Finding("header_missing_version", "high", rel, 1,
                           "Header present but no Version: x.y.z field", f"Add Version: {target_ver}")
                   for path, rel, text in texts
                   if _is_source(path) and has_ecosystem_header(text, path) and not extract_version(text))
    return out


def _inconsistency_findings(versions_in_files, manifest_versions) -> list[Finding]:
    found = set(versions_in_files) | {ver for _rel, _line, ver in manifest_versions}
    if len(found) <= 1:
        return []
    return [Finding(
        "version_inconsistent", "critical", ".", 0,
        f"Multiple versions in module files and manifests: {sorted(found)}. "
        "All files in a module must share ONE version (MAJOR.FEATURES.BUGS).",
        "Pick the release version, bump all file headers and package manifests together")]


def _scan_lines(rel: str, text: str) -> list[Finding]:
    """Secret and private-path findings, honouring inline allows with a reason."""
    out: list[Finding] = []
    lines = text.splitlines()
    for index, line in enumerate(lines):
        if len(line) > 4000:
            continue
        hits = secret_hits(line)
        kind = path_hit(line)
        if not hits and not kind:
            continue
        allowed = inline_allowed(lines, index)
        for rule in hits:
            if rule.rule not in allowed:
                out.append(Finding(rule.rule, rule.severity, rel, index + 1, rule.message,
                                   "Move it to runtime config (env / OpenBao) and rotate it; never commit",
                                   _redacted(line, hits)))
        if kind and kind not in allowed:
            # Internal DNS names document a design; addresses and machine paths point at one machine.
            out.append(Finding(kind, "medium" if kind == "lan_host" else "high", rel, index + 1, PATH_MESSAGES[kind],
                               "Use placeholders (path/to/..., <host>) or runtime config; "
                               "no personal paths or LAN details in GitHub trees",
                               _redacted(line, hits)))
    return out


def _mask(match: re.Match[str], rule) -> str:
    """Keep the context around a secret, show only its first characters."""
    whole = match.group(0)
    if "v" in rule.pattern.groupindex and match.group("v"):
        start, end = match.span("v")
        offset = match.start()
        return whole[:start - offset] + match.group("v")[:2] + "***" + whole[end - offset:]
    return whole[:4] + "***"


def _redacted(line: str, rules) -> str:
    """Snippet with every matched secret masked, so the report never repeats it."""
    text = line.strip()
    for rule in rules:
        text = rule.pattern.sub(functools.partial(_mask, rule=rule), text)
    return re.sub(r"[A-Za-z0-9+/_-]{24,}", lambda m: m.group(0)[:4] + "***", text)[:160]


def _keep(p: Path) -> bool:
    if any(part in SKIP for part in p.parts):
        return False
    if p.name.endswith(".example") or p.name.endswith(".example.json"):
        return False
    return True


def _iter_files(root: Path):
    """Filesystem walk, used outside git repositories."""
    for p in root.rglob("*"):
        if not p.is_file():
            continue
        if not _keep(p):
            continue
        yield p


def _git_toplevel(root: Path) -> Path | None:
    for candidate in (root, *root.parents):
        if (candidate / ".git").exists():
            return candidate
    return None


def _git_files(given: Path, root: Path) -> list[Path] | None:
    """Tracked + untracked-but-not-ignored files via git, or None when git cannot answer."""
    top = _git_toplevel(root)
    if top is None:
        return None
    # Trust only this repository, never "*". NAS shares report a foreign owner, and git
    # may see the repo as a mapped drive or as its UNC path, so name both forms.
    depth = len(root.relative_to(top).parts)
    given_abs = given.absolute()
    given_top = given_abs.parents[depth - 1] if 0 < depth <= len(given_abs.parents) else given_abs
    safe_dirs = list(dict.fromkeys([top.as_posix(), given_top.as_posix()]))
    cmd = ["git"]
    for form in safe_dirs:
        cmd += ["-c", f"safe.directory={form}"]
    cmd += ["-C", str(root), "ls-files", "-z", "--cached", "--others", "--exclude-standard"]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=120, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    out: list[Path] = []
    for raw in proc.stdout.split(b"\0"):
        if not raw:
            continue
        p = root / raw.decode("utf-8", errors="surrogateescape")
        if p.is_file() and _keep(p):
            out.append(p)
    return out


def _list_files(given: Path, root: Path) -> tuple[list[Path], str]:
    files = _git_files(given, root)
    if files is not None:
        return files, "git"
    return list(_iter_files(root)), "walk"


def changed_files(root: str | Path) -> list[str] | None:
    """Module-relative files changed against HEAD plus untracked ones; None outside git."""
    base = Path(root).expanduser().resolve()
    top = _git_toplevel(base)
    if top is None:
        return None
    cmd = ["git", "-c", f"safe.directory={top.as_posix()}", "-C", str(base),
           "status", "--porcelain", "-z", "-uall", "--", "."]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=60, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    out: list[str] = []
    entries = proc.stdout.split(b"\0")
    index = 0
    while index < len(entries):
        entry = entries[index].decode("utf-8", errors="surrogateescape")
        index += 1
        if len(entry) < 4:
            continue
        if entry[0] in "RC":
            index += 1  # rename/copy: the next entry is the old name
        if entry[:2].strip() == "D":
            continue
        try:
            out.append((top / entry[3:]).resolve().relative_to(base).as_posix())
        except ValueError:
            continue
    return out


def _read_text(path: Path) -> tuple[str, str]:
    """(text, problem): problem is '', 'binary', 'unreadable_file' or 'large_file_skipped'."""
    if path.suffix.lower() in BINARY_SUFFIX:
        return "", "binary"
    try:
        if path.stat().st_size > MAX_TEXT_BYTES:
            return "", "large_file_skipped"
        data = path.read_bytes()
    except OSError:
        return "", "unreadable_file"
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):  # UTF-16 text (PowerShell, .reg) has NUL bytes
        try:
            return data.decode("utf-16"), ""
        except UnicodeDecodeError:
            return "", "unreadable_file"
    if b"\0" in data[:NUL_SNIFF_BYTES]:
        return "", "binary"
    return data.decode("utf-8-sig", errors="ignore"), ""


def _rel(root: Path, path: Path) -> str:
    try:
        return str(path.relative_to(root)).replace("\\", "/")
    except ValueError:
        return str(path).replace("\\", "/")


def _is_source(path: Path) -> bool:
    return path.suffix.lower() in SOURCE_SUFFIX or path.name.lower() in SOURCE_NAMES


def _scan_readme(rel: str, text: str, github_mode: bool) -> list[Finding]:
    out: list[Finding] = []
    if not github_mode:
        return out
    if not re.search(r"(?im)^#{1,3}\s*(?:[^\w\s]\s*)?licen[cs]e\b", text) and not re.search(r"\bMIT\b", text):
        out.append(Finding("readme_missing_license", "medium", rel, 0, "README missing License section",
                           "Add ## License with MIT (c) J. Apps + link to LICENSE"))
    if not re.search(r"(?im)^#{1,3}\s*(?:[^\w\s]\s*)?support\b", text) and "contact@" not in text.lower():
        out.append(Finding("readme_missing_support", "low", rel, 0, "README missing Support & Contact block",
                           "Add Email / Website / Buy Me a Coffee (J. Apps standard)"))
    title = next((line for line in text.splitlines() if line.startswith("# ")), "")
    if not re.search(r"\bv?\d+\.\d+\.\d+\b", title):
        out.append(Finding("readme_missing_version", "medium", rel, 0,
                           "README title should state the module version (MAJOR.FEATURES.BUGS)",
                           "Title like: # Finja Weather API v1.0.0"))
    return out


def format_findings(findings: list[Finding], *, max_n: int = 60) -> str:
    if not findings:
        return "OK: no GitHub-Contract violations.\n"
    lines = [f"Findings: {len(findings)}", ""]
    for f in findings[:max_n]:
        loc = f"{f.path}:{f.line}" if f.line else f.path
        lines.append(f"[{f.severity.upper():<8}] {f.rule} @ {loc}")
        lines.append(f"  {f.message}")
        if f.snippet:
            lines.append(f"  > {f.snippet[:180]}")
        if f.suggestion:
            lines.append(f"  -> {f.suggestion}")
        lines.append("")
    if len(findings) > max_n:
        lines.append(f"... +{len(findings) - max_n} more")
    return "\n".join(lines) + "\n"
