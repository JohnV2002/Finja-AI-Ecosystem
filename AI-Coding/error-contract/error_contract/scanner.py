"""
======================================================================
                         Error Contract
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  error_contract/scanner.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 1.6.0
  Description:
    Find contract violations: swallowed errors, raw output, generic throws.

  New in v1.6.0:
    • Java, Kotlin and C# rules; one-line and multi-line swallows; promise .catch
    • Languages without rules are reported instead of passing as clean
    • Inline exceptions with a reason: error-contract: allow <rule> <reason>

  New in v1.4.0:
    • Skip files listed in scan_exclude; rejected entries become findings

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

import re
from pathlib import Path

from . import rules as R
from .detect import iter_files
from .exclusions import CONFIG_FILE, CONFIG_KEY, load_exclusions
from .models import ErrorCode, Finding, ProjectProfile, ScanReport
from .rules import Rule

MAX_FILES = 12000


def _rel(root: Path, path: Path) -> str:
    try:
        return str(path.relative_to(root)).replace("\\", "/")
    except ValueError:
        return path.name


def _read(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return None


def _finding(rule: Rule, prefix: str, rel: str, line: int, snippet: str, severity: str = "") -> Finding:
    return Finding(rule=rule.name, severity=severity or rule.severity, path=rel, line=line,
                   message=rule.message.format(prefix=prefix), snippet=snippet.strip()[:200],
                   suggestion=rule.suggestion.format(prefix=prefix))


def _line_at(text: str, pos: int) -> int:
    return text.count("\n", 0, pos) + 1


def _allowed(findings: list[Finding], lines: list[str]) -> list[Finding]:
    """Drop findings with a reasoned inline allow on their line or the line above."""
    def allowed(f: Finding) -> bool:
        for index in (f.line - 1, f.line - 2):
            if 0 <= index < len(lines):
                match = R.ALLOW_RE.search(lines[index])
                if match and match.group("rule") == f.rule:
                    return True
        return False
    return [f for f in findings if not allowed(f)]


# --- Python ------------------------------------------------------------------

def _py_block(lines: list[str], index: int, indent: int, rest: str) -> tuple[list[str], int]:
    """Body lines of an except clause (inline or indented) and the index after it."""
    inline = rest.strip()
    if inline and not inline.startswith("#"):
        return [inline], index + 1
    body: list[str] = []
    cursor = index + 1
    while cursor < len(lines):
        line = lines[cursor]
        if line.strip() and len(line) - len(line.lstrip()) <= indent:
            break
        if line.strip() and not line.strip().startswith("#"):
            body.append(line.strip())
        cursor += 1
    return body, cursor


def _py_except(match: re.Match[str], body: list[str]) -> Rule | None:
    what = R.PY_EXCEPT_AS.sub("", match.group("head")).strip()
    text = "\n".join(body)
    if not what:
        return None if re.search(r"^raise\s*$", text, re.M) else R.BARE_EXCEPT
    if not R.PY_BROAD.search(what):
        return None
    if body and all(R.PY_DROP.match(b) for b in body):
        return R.SWALLOWED
    if any(R.PY_PRINT.search(b) for b in body):
        return R.EXCEPT_PRINT
    if R.PY_HANDLED.search(text) or all(R.PY_CLEANUP.search(b) or R.PY_DROP.match(b) for b in body):
        return None
    return R.BROAD_UNSTRUCTURED


# Per-line Python rules besides except clauses: (pattern, rule).
_PY_LINE_RULES = (
    (R.PY_SUPPRESS, R.SWALLOWED),
    (R.PY_TRACEBACK, R.TRACEBACK_PRINT),
    (R.PY_GENERIC_RAISE, R.GENERIC_RAISE),
    (R.PY_UNEXPECTED, R.UNEXPECTED_999),
)


def _print_finding(rel: str, line: str, number: int, prefix: str, soft: bool) -> Finding:
    """raw_print, softer in CLI entry points and below `if __name__ == "__main__":`."""
    rule = R.RAW_PRINT_ERROR if R.PY_PRINT_ERROR.search(line) else R.RAW_PRINT
    severity = ""
    if soft:
        severity = "low" if rule is R.RAW_PRINT else "medium"
    return _finding(rule, prefix, rel, number, line, severity)


def _except_findings(rel: str, lines: list[str], prefix: str) -> tuple[list[Finding], set[int]]:
    """Findings for except clauses, and the body lines already covered by except_print."""
    findings: list[Finding] = []
    covered: set[int] = set()
    for index, line in enumerate(lines):
        match = R.PY_EXCEPT.match(line)
        if not match:
            continue
        body, end = _py_block(lines, index, len(match.group("indent")), match.group("rest"))
        rule = _py_except(match, body)
        if rule:
            findings.append(_finding(rule, prefix, rel, index + 1, line))
            if rule is R.EXCEPT_PRINT:
                covered.update(range(index + 1, end))
    return findings, covered


def scan_python_text(rel: str, text: str, prefix: str, *, cli: bool = False) -> list[Finding]:
    lines = text.splitlines()
    findings, covered = _except_findings(rel, lines, prefix)
    main_from = next((i for i, l in enumerate(lines) if l.startswith("if __name__")), len(lines))
    for index, line in enumerate(lines):
        if line.lstrip().startswith("#"):
            continue
        findings.extend(_finding(rule, prefix, rel, index + 1, line)
                        for pattern, rule in _PY_LINE_RULES if pattern.search(line))
        if R.PY_PRINT.search(line) and index not in covered:
            findings.append(_print_finding(rel, line, index + 1, prefix, cli or index > main_from))
    findings.sort(key=lambda f: f.line)
    return _allowed(findings, lines)


# --- brace languages ------------------------------------------------------------

def _block_end(text: str, open_pos: int) -> int:
    """Index after the brace that closes the block opened at open_pos (strings ignored)."""
    depth = 0
    for pos in range(open_pos, len(text)):
        char = text[pos]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return pos + 1
    return len(text)


def _catch_var(params: str, language: str) -> str:
    params = params.strip()
    if not params:
        return ""
    if language == "kotlin":
        return params.split(":", 1)[0].strip()
    words = re.findall(r"\w+", params)
    return words[-1] if words else ""


def _broad_catch(params: str | None, language: str) -> bool:
    if params is None or language == "javascript":
        return True
    return bool(R.BROAD_TYPES.search(params))


def _catch_findings(rel: str, text: str, lines: list[str], prefix: str, language: str) -> list[Finding]:
    """Empty catches (comments do not count) and broad catches that drop the error."""
    out: list[Finding] = []
    for match in R.CATCH_HEAD.finditer(text):
        body = text[match.end():_block_end(text, match.end() - 1) - 1]
        line = _line_at(text, match.start())
        if not R.COMMENT.sub("", body).strip():
            out.append(_finding(R.EMPTY_CATCH, prefix, rel, line, lines[line - 1]))
        elif _broad_catch(match.group("params"), language) and not _passes_error_on(
                body, _catch_var(match.group("params") or "", language)):
            out.append(_finding(R.BROAD_UNSTRUCTURED, prefix, rel, line, lines[line - 1]))
    return out


def _passes_error_on(body: str, var: str) -> bool:
    if R.BRACE_HANDLED.search(body):
        return True
    return bool(var) and re.search(rf"\b{re.escape(var)}\b", body) is not None


def scan_brace_text(rel: str, text: str, prefix: str, language: str) -> list[Finding]:
    lines = text.splitlines()
    findings = _catch_findings(rel, text, lines, prefix, language)
    if language == "javascript":
        for match in R.JS_PROMISE_SWALLOW.finditer(text):
            line = _line_at(text, match.start())
            findings.append(_finding(R.PROMISE_SWALLOW, prefix, rel, line, lines[line - 1]))
    findings.extend(_brace_lines(rel, lines, prefix, language))
    return _allowed(findings, lines)


def _brace_lines(rel: str, lines: list[str], prefix: str, language: str) -> list[Finding]:
    out: list[Finding] = []
    printer = R.PRINT_BY_LANGUAGE.get(language)
    thrower = R.GENERIC_THROW_BY_LANGUAGE.get(language)
    build_script = rel.endswith(".kts")
    for index, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith(("//", "*", "/*")):
            continue
        number = index + 1
        if language == "javascript" and R.JS_CONSOLE.search(line):
            out.append(_finding(R.CONSOLE_ERROR if R.JS_CONSOLE_ERROR.search(line) else R.CONSOLE,
                                prefix, rel, number, stripped))
        if printer and printer.search(line):
            error = re.search(rf"\b{R.ERROR_NAME}\b", line[printer.search(line).end():], re.IGNORECASE)
            rule = R.RAW_PRINT_ERROR if error else R.RAW_PRINT
            out.append(_finding(rule, prefix, rel, number, stripped, "low" if build_script else ""))
        if language in ("java", "kotlin") and R.STACK_TRACE.search(line):
            out.append(_finding(R.TRACEBACK_PRINT, prefix, rel, number, stripped))
        if thrower and thrower.search(line):
            out.append(_finding(R.GENERIC_RAISE, prefix, rel, number, stripped))
    return out


def scan_python_file(root: Path, path: Path, prefix: str) -> list[Finding]:
    text = _read(path)
    if text is None:
        return []
    return scan_python_text(_rel(root, path), text, prefix, cli=path.name in {"cli.py", "__main__.py"})


def scan_js_file(root: Path, path: Path, prefix: str) -> list[Finding]:
    text = _read(path)
    return [] if text is None else scan_brace_text(_rel(root, path), text, prefix, "javascript")


def scan_file(root: Path, path: Path, prefix: str) -> list[Finding]:
    """Findings for one source file in any language with rules; [] otherwise."""
    language = R.language_of(path.suffix)
    if language == "python":
        return scan_python_file(root, path, prefix)
    if not language:
        return []
    text = _read(path)
    return [] if text is None else scan_brace_text(_rel(root, path), text, prefix, language)


def source_codes(rel: str, text: str) -> list[ErrorCode]:
    """Numbered error classes declared in Java, Kotlin, C# or JS/TS source."""
    return [ErrorCode(code_num=int(m.group("num")), class_name=m.group("name"), base_class="",
                      source_file=rel, source_line=_line_at(text, m.start()))
            for m in R.SOURCE_CODE_CLASS.finditer(text)]


def _unchecked_findings(unchecked: dict[str, int]) -> list[Finding]:
    return [Finding(rule="language_unchecked", severity="low", path=".", line=0,
                    message=f"{count} {name} file(s) not checked: Error Contract has no {name} rules yet",
                    suggestion="Review their error paths by hand, or add rules to error_contract/rules.py.")
            for name, count in sorted(unchecked.items())]


def scan_project(
    root: str | Path,
    *,
    prefix: str = "",
    profile: ProjectProfile | None = None,
    include_info: bool = True,
) -> ScanReport:
    from .detect import detect_project

    root_p = Path(root).resolve()
    profile = profile or detect_project(root_p, prefix=prefix)
    pref = profile.prefix
    findings: list[Finding] = _structural_findings(root_p, profile, pref)

    exclusions = load_exclusions(root_p)
    findings.extend(Finding(rule="invalid_scan_exclude", severity="high", path=CONFIG_FILE, line=0,
                            message=error,
                            suggestion=f'Each {CONFIG_KEY} entry needs {{"path": "<glob>", "reason": "<why>"}}')
                    for error in exclusions.errors)

    suffixes = {s for group in R.LANGUAGES.values() for s in group} | set(R.UNCHECKED)
    checked: dict[str, int] = {}
    unchecked: dict[str, int] = {}
    local_codes: list[ErrorCode] = []
    for path in iter_files(root_p, suffixes, max_files=MAX_FILES):
        if exclusions.rules and exclusions.match(_rel(root_p, path)):
            continue
        language = R.language_of(path.suffix)
        if not language:
            name = R.UNCHECKED[path.suffix.lower()]
            unchecked[name] = unchecked.get(name, 0) + 1
            continue
        checked[language] = checked.get(language, 0) + 1
        findings.extend(scan_file(root_p, path, pref))
        if language != "python":
            text = _read(path)
            local_codes.extend(source_codes(_rel(root_p, path), text or ""))
    findings.extend(_unchecked_findings(unchecked))
    if profile.taxonomy and local_codes:
        findings.extend(_registry_findings(root_p, profile, pref, local_codes))
    if checked:
        profile.notes.append("Checked: " + ", ".join(f"{k} {v}" for k, v in sorted(checked.items())))

    if not include_info:
        findings = [f for f in findings if f.severity != "info"]
    return ScanReport(profile=profile, findings=findings, exclusions=exclusions)


def _structural_findings(root_p: Path, profile: ProjectProfile, pref: str) -> list[Finding]:
    findings: list[Finding] = []
    if not profile.exceptions_path and not profile.contract_path:
        findings.append(Finding(
            rule="missing_taxonomy", severity="critical", path=".", line=0,
            message="No exceptions source / error_contract.json Source of Truth",
            suggestion=f'Run: error-contract scaffold . --prefix {pref} --name "{root_p.name}"'))
    elif profile.taxonomy and profile.taxonomy.style == "finja_app_error" and not profile.taxonomy.has_set_code_prefix:
        findings.append(Finding(
            rule="missing_set_code_prefix", severity="medium",
            path=_rel(root_p, Path(profile.exceptions_path)) if profile.exceptions_path else ".", line=0,
            message="exceptions module has no set_code_prefix - branding stays generic",
            suggestion="Add set_code_prefix() and call it at boot with project prefix"))
    # A JSON legend as taxonomy only repeats the legend; its codes are not local declarations.
    if profile.taxonomy and profile.taxonomy.style != "json_contract":
        findings.extend(_registry_findings(root_p, profile, pref, profile.taxonomy.codes))
    return findings


def _registry_findings(root_p: Path, profile: ProjectProfile, pref: str,
                       local_codes: list[ErrorCode]) -> list[Finding]:
    """The namespace legend is the Grundbuch: local numbered classes must agree with it."""
    from .ledger import canonical_registry_path, check_local_against_ledger, load_namespace_ledger
    from .registry import resolve_project

    resolved = resolve_project(root_p)
    if resolved.get("status") != "known" or not canonical_registry_path(pref, root_p).is_file():
        return []
    owner = resolved["project"].get("id") or ""
    ledger = load_namespace_ledger(pref, root_p)
    default = _rel(root_p, Path(profile.exceptions_path)) if profile.exceptions_path else "."
    by_num = {c.code_num: c for c in local_codes}
    out: list[Finding] = []
    for issue in check_local_against_ledger(ledger, prefix=pref, local_codes=local_codes, owner_id=owner):
        severity = "high" if issue["issue"] == "local_unregistered" else issue["severity"]
        local = by_num.get(int(str(issue.get("code", "")).rsplit("-", 1)[-1] or 0))
        where = local.source_file if local and local.source_file else default
        line = local.source_line if local and local.source_file else 0
        out.append(Finding(rule=f"registry_{issue['issue']}", severity=severity, path=where, line=line,
                           message=issue["message"],
                           suggestion="Use `error-contract create` or reconcile the repo-root error_contract.json legend."))
    return out
