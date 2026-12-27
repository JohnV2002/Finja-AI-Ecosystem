"""
======================================================================
                         Error Contract
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  error_contract/ambient.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 1.8.0
  Description:
    Preflight, baseline gate, session dirty tracking for ambient enforcement.

  New in v1.8.0:
    • Edits are grouped by the project they lie in; a clean project settles only its own edits

  New in v1.7.1:
    • Drive-letter and UNC spellings of one project match; foreign edits never mean "all files"
    • A forced gate ignores the stored session and says which files it checked

  New in v1.6.0:
    • Baseline keys without line numbers; legacy baselines migrate
    • Exact edited-file matching; a late baseline never absorbs this session

  New in v1.4.0:
    • Preflight brief and gate output show scan_exclude counts

  New in v1.0.0:
    • Production release packaging for public GitHub
    • Cross-project engine, ambient hooks, global code ledger
    • See repository README.md / INSTALL.md / AMBIENT.md

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License.

======================================================================
"""

from __future__ import annotations

import hashlib
import json
import os
import posixpath
import re
import subprocess
import time
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable, Optional

from .detect import detect_project
from .exclusions import CONFIG_FILE, CONFIG_KEY, load_exclusions
from .models import Finding, ScanReport
from .registry import _norm_path, _project_exemption, load_registry, resolve_project
from .scanner import scan_project

CODE_MARKERS = (
    "pyproject.toml",
    "package.json",
    "Cargo.toml",
    "go.mod",
    "composer.json",
    "requirements.txt",
    "setup.py",
    "Pipfile",
    "pom.xml",
    "build.gradle",
    "CMakeLists.txt",
    ".git",
    "core/exceptions.py",
    "exceptions.py",
    "ERROR_CONTRACT.md",
    "contracts/error_contract.json",
    "contracts/error_contract.module.json",
)

EDIT_TOOLS = {
    "search_replace",
    "write",
    "Write",
    "Edit",
    "MultiEdit",
    "str_replace",
    "apply_patch",
    "create_file",
    "delete_file",
}


def is_code_project(root: str | Path) -> bool:
    """Fail-soft: random TEMP / Downloads junk must not look like a repo."""
    root = Path(root)
    if not root.is_dir():
        return False
    # Never treat common non-project homes as code (unless they have real markers)
    noise_names = {"temp", "tmp", "downloads", "desktop", "appdata", "cache"}
    # Strong project markers first
    strong = (
        "pyproject.toml",
        "package.json",
        "Cargo.toml",
        "go.mod",
        "composer.json",
        "requirements.txt",
        "setup.py",
        "Pipfile",
        "pom.xml",
        "build.gradle",
        "CMakeLists.txt",
        ".git",
        "core/exceptions.py",
        "exceptions.py",
        "ERROR_CONTRACT.md",
        "contracts/error_contract.json",
        "contracts/error_contract.module.json",
        "AGENTS.md",
        "CLAUDE.md",
    )
    for name in strong:
        if (root / name).exists():
            return True
    # Weak: src-like layout with source files (not bare TEMP dumps)
    try:
        for sub in ("src", "app", "lib", "core", "packages", "backend", "frontend"):
            d = root / sub
            if d.is_dir():
                for p in d.rglob("*"):
                    if p.suffix.lower() in {".py", ".ts", ".tsx", ".js", ".jsx", ".go", ".rs", ".cs"}:
                        return True
                    break
        # Root-level sources only if not a known noise directory name
        if root.name.lower() in noise_names or "temp" in root.as_posix().lower().replace("\\", "/"):
            return False
        src_count = 0
        for p in root.iterdir():
            if p.suffix.lower() in {".py", ".ts", ".tsx", ".js", ".jsx", ".go", ".rs", ".cs"}:
                src_count += 1
                if src_count >= 2:
                    return True
    except OSError:
        return False
    return False


def project_cache_dir(root: Path) -> Path:
    d = root / ".error_contract"
    d.mkdir(parents=True, exist_ok=True)
    return d


def session_state_path(session_id: str = "") -> Path:
    base = Path.home() / ".error_contract" / "sessions"
    base.mkdir(parents=True, exist_ok=True)
    sid = session_id or os.environ.get("GROK_SESSION_ID") or "default"
    # safe filename
    h = hashlib.sha256(sid.encode("utf-8")).hexdigest()[:16]
    return base / f"{h}.json"


def load_session_state(session_id: str = "") -> dict[str, Any]:
    path = session_state_path(session_id)
    if not path.is_file():
        return {
            "session_id": session_id or os.environ.get("GROK_SESSION_ID") or "default",
            "dirty": False,
            "edited_files": [],
            "preflight": None,
            "gate_blocks": 0,
            "updated_at": 0,
        }
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return {
            "session_id": session_id or "default",
            "dirty": False,
            "edited_files": [],
            "preflight": None,
            "gate_blocks": 0,
            "updated_at": 0,
        }


def save_session_state(state: dict[str, Any], session_id: str = "") -> Path:
    path = session_state_path(session_id or state.get("session_id") or "")
    state["updated_at"] = time.time()
    path.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


BASELINE_VERSION = 2


def legacy_key(f: Finding | dict[str, Any]) -> str:
    """Baseline key up to 1.5.0: tied to the line number, so any edit above shifted it."""
    if isinstance(f, Finding):
        return f"{f.rule}|{f.path}|{f.line}|{f.message}"
    return f"{f.get('rule')}|{f.get('path')}|{f.get('line')}|{f.get('message')}"


def finding_keys(findings: list[Finding]) -> list[str]:
    """Line-independent keys: rule, file, normalized code and the occurrence of that code in the file."""
    seen: dict[str, int] = {}
    keys: list[str] = []
    for f in sorted(findings, key=lambda x: (x.path, x.line)):
        code = " ".join((f.snippet or f.message).split())
        digest = hashlib.sha256(code.encode("utf-8")).hexdigest()[:16]
        base = f"{f.rule}|{f.path}|{digest}"
        seen[base] = seen.get(base, 0) + 1
        keys.append(f"{base}|{seen[base]}")
    return keys


def keyed(findings: list[Finding]) -> list[tuple[str, Finding]]:
    ordered = sorted(findings, key=lambda x: (x.path, x.line))
    return list(zip(finding_keys(ordered), ordered))


def finding_key(f: Finding) -> str:
    """Key of a single finding (first occurrence of its code in the file)."""
    return finding_keys([f])[0]


def baseline_path(root: Path) -> Path:
    return project_cache_dir(root) / "baseline.json"


def load_baseline(root: Path) -> set[str]:
    """Baseline keys; legacy line-number baselines come back prefixed with 'legacy:'."""
    p = baseline_path(root)
    if not p.is_file():
        return set()
    try:
        data = json.loads(p.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return set()
    keys = set(data.get("keys") or [])
    if data.get("version") != BASELINE_VERSION:
        return {f"legacy:{k}" for k in keys}
    return keys


def _write_baseline(root: Path, prefix: str, keys: list[str]) -> Path:
    p = baseline_path(root)
    p.write_text(
        json.dumps({"version": BASELINE_VERSION, "prefix": prefix, "count": len(keys),
                    "keys": sorted(keys), "saved_at": time.time()}, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return p


def save_baseline(root: Path, report: ScanReport) -> Path:
    return _write_baseline(root, report.profile.prefix, finding_keys(report.findings))


def baseline_debt(root: Path, report: ScanReport) -> set[str]:
    """Current keys that belong to the baseline; a legacy baseline is migrated on the way."""
    base = load_baseline(root)
    pairs = keyed(report.findings)
    if not any(k.startswith("legacy:") for k in base):
        return base
    known = [key for key, f in pairs if f"legacy:{legacy_key(f)}" in base]
    _write_baseline(root, report.profile.prefix, known)
    return set(known)


def preflight(root: str | Path, *, session_id: str = "", quiet: bool = False) -> dict[str, Any]:
    """Resolve project + write ACTIVE.md; soft-skip non-code dirs."""
    root_p = Path(root).expanduser().resolve()
    result: dict[str, Any] = {
        "ok": True,
        "path": str(root_p),
        "is_code_project": is_code_project(root_p),
        "status": "skip",
        "brief": "",
    }
    if not result["is_code_project"]:
        result["brief"] = "not a code project - error-contract ambient skip"
        return result

    resolved = resolve_project(root_p)
    if resolved["status"] == "exempt":
        brief = (
            "ERROR CONTRACT PREFLIGHT\n"
            f"project: {root_p.name}\n"
            "status: exempt\n"
            f"reason: {resolved['reason']}\n"
            "ACTION: onboarding and automatic gate skipped"
        )
        state = load_session_state(session_id)
        state["preflight"] = {
            "path": str(root_p),
            "status": "exempt",
            "prefix": "",
            "resolved": resolved,
            "exceptions_path": "",
            "active_md": "",
        }
        state["workspace_root"] = str(root_p)
        save_session_state(state, session_id)
        result.update(status="exempt", brief=brief, resolved=resolved)
        return result

    profile = detect_project(
        root_p,
        prefix=resolved.get("effective_prefix") or "",
    )
    if resolved["status"] == "known":
        profile.prefix = resolved["effective_prefix"]
        if profile.taxonomy:
            profile.taxonomy.prefix = profile.prefix

    brief_lines = [
        f"ERROR CONTRACT PREFLIGHT",
        f"project: {root_p.name}",
        f"status: {resolved['status']}",
        f"prefix: {profile.prefix}",
    ]
    if resolved["status"] == "known":
        proj = resolved["project"]
        brief_lines += [
            f"id: {proj.get('id')}",
            f"mode: {proj.get('mode')}",
            f"parent: {proj.get('parent_id') or '-'}",
            f"owners: {','.join(proj.get('owners') or []) or '-'}",
            f"ecosystem: {','.join(proj.get('ecosystem') or []) or '-'}",
            f"module_default: {proj.get('module_default') or '-'}",
        ]
    else:
        brief_lines += [
            "ACTION: needs_onboard - ask human before inventing codes",
            f"suggested_prefix: {resolved.get('suggested_prefix')}",
            f"suggested_id: {resolved.get('suggested_id')}",
        ]
    def local_display(value: str) -> str:
        if not value:
            return "(none)"
        try:
            return Path(value).resolve().relative_to(root_p).as_posix()
        except ValueError:
            return Path(value).name

    brief_lines += [
        f"exceptions: {local_display(profile.exceptions_path)}",
        f"contract: {local_display(profile.contract_path)}",
        f"detected: {', '.join(profile.detected_systems) or '-'}",
    ]
    exclusions = load_exclusions(root_p)
    if exclusions.rules or exclusions.errors:
        brief_lines.append(
            f"scan_exclude: {len(exclusions.rules)} rule(s) in {CONFIG_FILE}:{CONFIG_KEY}"
            + (f", {len(exclusions.errors)} REJECTED (missing reason/path)" if exclusions.errors else "")
        )
    brief_lines += [
        "",
        "RULES: no print/console as error path; use AppError + PREFIX-xxx;",
        "broad except must wrap UnexpectedError or dedicated code;",
        "after edits: ambient gate runs slap (new findings only).",
    ]
    brief = "\n".join(brief_lines)

    # Write project-local ACTIVE brief (agents can read; hooks enforce)
    active = project_cache_dir(root_p) / "ACTIVE.md"
    active.write_text(
        "# Error Contract - session preflight (auto)\n\n```\n" + brief + "\n```\n",
        encoding="utf-8",
    )

    # Seed baseline if missing (existing debt becomes baseline, not a gate)
    if baseline_path(root_p).is_file() and resolved["status"] == "known":
        try:
            baseline_debt(root_p, scan_project(root_p, prefix=profile.prefix, include_info=False))
        except (OSError, ValueError) as exc:
            brief_lines.append(f"baseline: migration failed ({type(exc).__name__})")
    if not baseline_path(root_p).is_file() and resolved["status"] == "known":
        try:
            report = scan_project(root_p, prefix=profile.prefix, include_info=False)
            save_baseline(root_p, report)
            brief_lines.append(f"baseline: seeded ({len(report.findings)} existing findings)")
            brief = "\n".join(brief_lines)
            active.write_text(
                "# Error Contract - session preflight (auto)\n\n```\n" + brief + "\n```\n",
                encoding="utf-8",
            )
        except Exception:
            pass

    state = load_session_state(session_id)
    state["preflight"] = {
        "path": str(root_p),
        "status": resolved["status"],
        "prefix": profile.prefix,
        "resolved": resolved if resolved["status"] == "known" else {
            "status": "needs_onboard",
            "suggested_prefix": resolved.get("suggested_prefix"),
            "suggested_id": resolved.get("suggested_id"),
        },
        "exceptions_path": profile.exceptions_path,
        "active_md": str(active),
    }
    state["workspace_root"] = str(root_p)
    save_session_state(state, session_id)

    result.update(
        {
            "status": resolved["status"],
            "prefix": profile.prefix,
            "brief": brief,
            "active_md": str(active),
            "resolved": resolved,
            "profile": {
                "exceptions_path": profile.exceptions_path,
                "contract_path": profile.contract_path,
                "detected": profile.detected_systems,
            },
        }
    )
    return result


def mark_edit(
    *,
    path: str = "",
    tool_name: str = "",
    session_id: str = "",
    workspace_root: str = "",
) -> dict[str, Any]:
    state = load_session_state(session_id)
    if tool_name and tool_name not in EDIT_TOOLS and tool_name not in {
        "run_terminal_command",  # may edit via shell; only mark if path given
        "Bash",
    }:
        # Only track known edit tools; shell alone without path is ignored
        if tool_name not in EDIT_TOOLS:
            return {"dirty": state.get("dirty", False), "tracked": False}

    if tool_name in EDIT_TOOLS or path:
        state["dirty"] = True
        state["gate_blocks"] = 0  # a new edit earns a fresh gate run
        if path:
            p = path.replace("\\", "/")
            if workspace_root and not _ABSOLUTE.match(p):
                # One session can touch several projects: keep where a relative path belongs.
                p = posixpath.join(workspace_root.replace("\\", "/"), p)
            files = list(state.get("edited_files") or [])
            if p not in files:
                files.append(p)
            state["edited_files"] = files[-200:]
        elif workspace_root:
            # An edit that does not say where: the whole project counts as edited.
            whole = list(state.get("whole_projects") or [])
            state["whole_projects"] = whole if workspace_root in whole else [*whole, workspace_root]
        if workspace_root:
            state["workspace_root"] = workspace_root
        save_session_state(state, session_id)
        return {"dirty": True, "tracked": True, "files": state.get("edited_files")}
    return {"dirty": state.get("dirty", False), "tracked": False}


_ABSOLUTE = re.compile(r"^(?:[A-Za-z]:/|/)")


@lru_cache(maxsize=None)
def _drive_target(letter: str) -> str:
    """Where a drive letter points (mapped share or subst folder), else the drive itself."""
    drive = f"{letter}:"
    if os.name != "nt":
        return drive
    try:
        return Path(f"{drive}/").resolve().as_posix().rstrip("/")
    except OSError:
        return drive


def _relative_to(roots: list[Path], raw: str) -> str | None:
    """A recorded path relative to one of the spellings of a project root; None when it lies outside."""
    fold = str.lower if os.name == "nt" else str
    prefixes = {fold(r.as_posix().rstrip("/")) + "/" for r in roots}
    text = posixpath.normpath(str(raw or "").strip().replace("\\", "/")) if raw else ""
    if not text or text == "." or text.startswith("../"):
        return None
    if not _ABSOLUTE.match(text):
        return text
    spellings = [text]
    if text[1:3] == ":/":
        spellings.append(_drive_target(text[0]) + text[2:])
    return next((s[len(p):] for s in spellings for p in prefixes if fold(s).startswith(p)), None)


def _edited_relative(roots: list[Path], edited: list[str]) -> set[str]:
    """Edited paths as project-relative POSIX paths; empty and outside paths are dropped.

    Paths from the session state never reach the filesystem: only their drive letter is looked up.
    ``roots`` holds the workspace as given and as resolved (Z: may resolve to a UNC share), and an
    edit counts under its own spelling or under the share its drive letter is mapped to.
    """
    found = (_relative_to(roots, raw) for raw in edited)
    return {rel for rel in found if rel is not None}


@dataclass
class EditedProject:
    """What a session edited in one project; ``whole`` when an edit did not name its file."""

    root: Path
    files: dict[str, str] = field(default_factory=dict)  # as recorded -> resolved
    whole: list[str] = field(default_factory=list)


def _project_root(folder: Path, workspace: Path, registered: set[str]) -> Path | None:
    """Nearest folder upwards that is a project: registered, exempt, or with a baseline of its own.

    The workspace of the session counts too, but only below all of these: a session can sit in a
    subfolder. Anything else is no project of ours, so nothing is checked or written there.
    """
    for candidate in (folder, *folder.parents):
        if (candidate.as_posix().lower() in registered or _project_exemption(candidate)
                or (candidate / ".error_contract" / "baseline.json").is_file()):
            return candidate
    inside = workspace == folder or workspace in folder.parents
    return workspace if inside and is_code_project(workspace) else None


def edited_projects(workspace: str | Path, state: dict[str, Any]) -> list[EditedProject]:
    """The session's edits grouped by the project they lie in; gone files and foreign folders drop out.

    Unlike ``_edited_relative`` this does ask the filesystem, on purpose: which project a file lies
    in is a question about the folders above it. It only looks for project markers there, and the
    gate reads nothing outside the project found.
    """
    here = Path(workspace).expanduser().resolve()
    registered = {_norm_path(raw) for entry in load_registry().projects for raw in entry.paths}
    projects: dict[Path, EditedProject] = {}
    files = state.get("edited_files") or []
    for raw in files:
        path = (here / raw).resolve()
        root = _project_root(path.parent, here, registered) if path.is_file() else None
        if root:
            projects.setdefault(root, EditedProject(root)).files[raw] = path.as_posix()
    # Dirty without any record means an edit of unknown place: check where the session sits.
    for raw in state.get("whole_projects") or ([] if files else [str(here)]):
        root = _project_root((here / raw).resolve(), here, registered)
        if root:
            projects.setdefault(root, EditedProject(root)).whole.append(raw)
    return list(projects.values())


def clear_edits(session_id: str, files: Iterable[str], whole: Iterable[str]) -> None:
    """Forget edits that are settled; the session stays dirty while others are left.

    Loads the state again, so an edit recorded while the gate was scanning survives.
    """
    state = load_session_state(session_id)
    files, whole = set(files), set(whole)
    state["edited_files"] = [f for f in state.get("edited_files") or [] if f not in files]
    state["whole_projects"] = [w for w in state.get("whole_projects") or [] if w not in whole]
    state["dirty"] = bool(state["edited_files"] or state["whole_projects"])
    save_session_state(state, session_id)


def _git_changes(root: Path) -> set[str]:
    """Files changed against HEAD plus untracked ones, project-relative; empty when git cannot tell."""
    top = next((p for p in (root, *root.parents) if (p / ".git").exists()), None)
    if top is None:
        return set()
    # Read-only on purpose: no index refresh, no hooks. NAS shares report a foreign owner, so trust this repo.
    git = ["git", "--no-optional-locks", "-c", f"safe.directory={top.as_posix()}", "-c", "core.fsmonitor=false",
           "-C", str(root)]
    changed: set[str] = set()
    for query in (["diff", "--name-only", "--relative", "--diff-filter=d", "--no-ext-diff", "-z", "HEAD"],
                  ["ls-files", "--others", "--exclude-standard", "-z"]):
        try:
            run = subprocess.run([*git, *query], capture_output=True, timeout=60, check=False)
        except (OSError, subprocess.SubprocessError):
            return set()
        if run.returncode != 0:
            return set()
        changed |= {os.fsdecode(name) for name in run.stdout.split(b"\0") if name}
    # Our own state folder is no change of the project, even where nobody ignores it.
    return {name for name in changed if not name.startswith(".error_contract/")}


def gate(
    root: str | Path,
    *,
    session_id: str = "",
    only_edited: bool = True,
    include_info: bool = False,
    max_report: int = 20,
    force: bool = False,
    files: list[str] | None = None,
) -> dict[str, Any]:
    """Compare current scan vs baseline; optionally filter to edited files.

    Returns ok=True if no NEW actionable findings; ``scope`` says which files were checked.
    The files come from the session: edits that all belong to other projects are a skip, and only
    an edit recorded without a path means all files. A clean result settles this project's edits.
    ``files`` names them instead ([] = all files) and ``force`` takes git's changes, else all
    files; both leave the stored session alone.
    """
    root_p = Path(root).expanduser().resolve()
    out: dict[str, Any] = {
        "ok": True,
        "skipped": False,
        "path": str(root_p),
        "new_findings": [],
        "existing_debt": 0,
        "scanned": 0,
    }
    if not is_code_project(root_p):
        out["skipped"] = True
        out["reason"] = "not_code_project"
        return out

    state = load_session_state(session_id)
    from_session = files is None and not force
    if from_session and not state.get("dirty"):
        out["skipped"] = True
        out["reason"] = "no_edits_this_session"
        return out

    pref = ""
    resolved = resolve_project(root_p)
    if resolved["status"] == "exempt":
        out["skipped"] = True
        out["reason"] = "error_contract_exempt"
        return out

    roots = [Path(root).expanduser(), root_p]
    recorded = (state.get("edited_files") or []) if from_session else files or []
    edited = _edited_relative(roots, recorded)
    whole = state.get("whole_projects") or [] if from_session else []
    whole_here = [raw for raw in whole if _relative_to(roots, f"{raw}/x") is not None]
    kind = "edited file(s)"
    if force and files:
        kind = "named file(s)"
        if not any((root_p / rel).is_file() for rel in edited):
            out["ok"] = False
            out["summary"] = f"gate: FAIL - nothing checked, no such file in this project: {', '.join(files)}"
            return out
    elif force and only_edited:
        kind = "changed file(s) from git"
        edited = _git_changes(root_p)
    elif whole_here:
        edited = set()
    elif only_edited and (recorded or whole) and not edited:
        # Still dirty: the project these edits belong to has not been checked yet.
        out["skipped"] = True
        out["reason"] = "no_edits_in_this_project"
        return out
    out["scope"] = f"{len(edited)} {kind}" if only_edited and edited else "all files"

    if resolved["status"] == "known":
        pref = resolved["effective_prefix"]
    else:
        # Prefer this cwd's detect/taxonomy; only reuse session preflight if same root
        same_root = (state.get("workspace_root") or "").replace("\\", "/").lower() == str(
            root_p
        ).replace("\\", "/").lower()
        if same_root and (state.get("preflight") or {}).get("prefix"):
            pref = state["preflight"]["prefix"]
        else:
            try:
                prof = detect_project(root_p)
                pref = prof.prefix or ""
            except Exception:
                pref = ""

    report = scan_project(root_p, prefix=pref, include_info=include_info)
    # drop pure info
    findings = [f for f in report.findings if f.severity in {"critical", "high", "medium"}]
    out["scanned"] = len(findings)
    if report.exclusions is not None:
        out["excluded"] = report.exclusions.excluded_count

    # Empty baseline file is valid (0 debt). Seeded late (no preflight), it takes only files
    # this session did not touch: the session's own findings never become baseline debt.
    # A forced check of all files has nothing to set aside, so it reports instead of seeding.
    has_baseline = baseline_path(root_p).is_file()
    if not has_baseline and (edited or not force):
        _write_baseline(root_p, report.profile.prefix,
                        [k for k, f in keyed(report.findings) if f.path.replace("\\", "/") not in edited])
        out["baseline_seeded"] = True

    base = baseline_debt(root_p, report)
    new: list[Finding] = []
    existing = 0
    for key, f in keyed(findings):
        if key in base:
            existing += 1
            continue
        if only_edited and edited and f.path.replace("\\", "/") not in edited:
            continue
        new.append(f)

    out["existing_debt"] = existing
    out["new_findings"] = [f.to_dict() for f in new[:max_report]]
    out["new_count"] = len(new)
    out["prefix"] = report.profile.prefix
    out["edited_files"] = sorted(edited)

    if new:
        out["ok"] = False
        out["summary"] = _format_new(new, report.profile.prefix, max_report, out["scope"], root_p)
        if not has_baseline and not out.get("baseline_seeded"):
            out["summary"] += "\nNo baseline yet, so old findings count as new: error-contract baseline . accepts them."
    else:
        out["ok"] = True
        if from_session:
            # Settled here, but edits in other projects of this session stay open.
            clear_edits(session_id, [raw for raw in recorded if _relative_to(roots, raw) is not None], whole_here)
    return out


def _format_new(findings: list[Finding], prefix: str, limit: int, scope: str, root: Path) -> str:
    lines = [
        f"Error Contract gate: {len(findings)} NEW violation(s) vs baseline in {root.name} "
        f"(prefix={prefix}, checked: {scope}).",
        f"Project folder: {root.as_posix()}",
        "Fix these before declaring the task complete (or justify + update baseline).",
        "",
    ]
    for f in findings[:limit]:
        loc = f"{f.path}:{f.line}" if f.line else f.path
        lines.append(f"- [{f.severity}] {f.rule} @ {loc}: {f.message}")
        if f.suggestion:
            lines.append(f"  -> {f.suggestion}")
    if len(findings) > limit:
        lines.append(f"... +{len(findings) - limit} more")
    lines.append("")
    lines.append("Commands (in the project folder): error-contract slap . | error-contract gate . | error-contract baseline .")
    return "\n".join(lines)


def format_preflight(result: dict[str, Any]) -> str:
    if not result.get("is_code_project"):
        return f"preflight: skip ({result.get('brief')})\n"
    return (result.get("brief") or "") + "\n"


def format_gate(result: dict[str, Any]) -> str:
    if result.get("skipped"):
        return f"gate: skip ({result.get('reason')})\n"
    if result.get("ok"):
        return (
            f"gate: OK - no new violations (checked: {result.get('scope')}, "
            f"scanned={result.get('scanned')}, baseline_debt={result.get('existing_debt')}, "
            f"excluded={result.get('excluded', 0)})\n"
        )
    return (result.get("summary") or "gate: FAIL") + "\n"
