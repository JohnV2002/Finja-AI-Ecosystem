"""
======================================================================
                        Communication Contract
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  communication_contract / cli.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 0.8.0
  Description: Command line: detect, init, validate, scan, gate, plan,
               preflight, install-skills.

  New in v0.3.0:
    - informational commands return nothing (exit code 0)
  New in v0.2.0:
    - First CLI; gate blocks on critical/high findings and on a broken
      contract

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License.

======================================================================
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from . import __version__
from .contract import load_contract, open_items, validate_contract, write_contract
from .detect import detect_project
from .install_skills import install_skills
from .models import BLOCKING, Finding
from .scanner import changed_files, scan_project


def _print_json(value) -> None:
    print(json.dumps(value, indent=2, ensure_ascii=False))


def _print_findings(findings: list[Finding]) -> None:
    for item in findings:
        print(f"  [{item.severity.upper():<8}] {item.rule}  {item.path}:{item.line}  {item.title}")
        if item.snippet:
            print(f"             {item.snippet}")
        print(f"             fix: {item.fix}")


def _summary(findings: list[Finding]) -> str:
    counts = Counter(item.severity for item in findings)
    return ", ".join(f"{counts.get(level, 0)} {level}" for level in ("critical", "high", "medium", "low"))


def cmd_detect(args: argparse.Namespace) -> None:
    profile = detect_project(args.path)
    if args.json:
        _print_json(profile.to_dict())
        return
    print(f"Project    : {profile.project_id}")
    if profile.exempt:
        print(f"Status     : EXEMPT ({profile.exemption_reason})")
        return
    print(f"Contract   : {'present' if profile.contract else 'missing (communication-contract init .)'}")
    print(f"Languages  : {', '.join(profile.languages) or '-'}")
    print(f"Serves HTTP: {', '.join(profile.serves_http) or '-'}")
    print(f"Calls HTTP : {', '.join(profile.calls_http) or '-'}")


def cmd_init(args: argparse.Namespace) -> None:
    profile = detect_project(args.path)
    if profile.exempt:
        print(f"Skipped: {profile.project_id} is Communication Contract exempt ({profile.exemption_reason}).")
        return
    target, written = write_contract(args.path, force=args.force)
    print(f"{'Created' if written else 'Kept'}: {target}")
    if written:
        print("Declare every action in 'serves' and 'calls'; ask the human which links exist.")


def cmd_validate(args: argparse.Namespace) -> int:
    problems = validate_contract(args.path)
    if problems:
        print("Communication Contract violations:")
        for problem in problems:
            print(f"  - {problem}")
        return 1
    print("OK: communication_contract.json follows schema 1.0.")
    return 0


def cmd_scan(args: argparse.Namespace) -> int:
    findings = scan_project(args.path, contract=load_contract(args.path))
    if args.json:
        _print_json([item.to_dict() for item in findings])
    else:
        print("=== Communication Contract scan ===")
        print(f"Findings: {_summary(findings)}")
        _print_findings(findings)
    return 1 if any(item.severity in BLOCKING for item in findings) else 0


def cmd_gate(args: argparse.Namespace) -> int:
    contract = load_contract(args.path)
    files = None if args.all else changed_files(args.path)
    scope = "all files" if files is None else f"{len(files)} changed file(s)"
    findings = scan_project(args.path, contract=contract, only=files)
    blocking = [item for item in findings if item.severity in BLOCKING]
    problems = validate_contract(args.path) if (Path(args.path) / "communication_contract.json").exists() else []
    print(f"=== Communication Contract gate ({scope}) ===")
    for problem in problems:
        print(f"  contract: {problem}")
    if blocking:
        _print_findings(blocking)
    if blocking or problems:
        print(f"BLOCKED: {len(blocking)} critical/high finding(s), {len(problems)} contract problem(s).")
        return 1
    print(f"OK ({_summary(findings)}).")
    return 0


def _plan_lines(path: str) -> tuple[str, list[str]]:
    profile = detect_project(path)
    contract = load_contract(path)
    steps: list[str] = []
    if contract is None:
        if profile.serves_http or profile.calls_http:
            steps.append("Run 'communication-contract init .' and declare served and called actions.")
        else:
            steps.append("No HTTP server or client found; add a contract with exempt + reason if that stays so.")
    else:
        steps.extend(f"Fix contract: {problem}" for problem in validate_contract(path))
        steps.extend(open_items(contract))
    findings = scan_project(path, contract=contract)
    by_rule = Counter(item.rule for item in findings)
    for rule, count in by_rule.most_common():
        sample = next(item for item in findings if item.rule == rule)
        steps.append(f"{rule} x{count} ({sample.severity}): {sample.title}. {sample.fix}")
    steps.append("Sign service-to-service requests with jcomm (RFC 9421); one key per caller, keys in OpenBao.")
    return profile.project_id, steps


def cmd_plan(args: argparse.Namespace) -> None:
    profile = detect_project(args.path)
    if profile.exempt:
        print(f"Communication plan: skip ({profile.exemption_reason})")
        return
    project, steps = _plan_lines(args.path)
    print(f"=== Communication plan: {project} ===")
    for number, step in enumerate(steps, start=1):
        print(f"{number}. {step}")


def cmd_preflight(args: argparse.Namespace) -> None:
    root = Path(args.path).expanduser().resolve()
    profile = detect_project(root)
    if profile.exempt:
        print(f"communication-contract preflight: exempt ({profile.exemption_reason})")
        return
    if not profile.languages:
        print("communication-contract preflight: skip (not a code project)")
        return
    contract = load_contract(root)
    findings = scan_project(root, contract=contract)
    served = len((contract or {}).get("serves", []) or [])
    called = len((contract or {}).get("calls", []) or [])
    lines = [
        f"# Communication Contract — {profile.project_id}",
        "",
        f"- Contract: {'present' if contract else 'MISSING (communication-contract init .)'}",
        f"- Service id: {(contract or {}).get('service', '-')}",
        f"- Declared actions: {served} served, {called} called",
        f"- HTTP: serves {', '.join(profile.serves_http) or '-'}; calls {', '.join(profile.calls_http) or '-'}",
        f"- Scan: {_summary(findings)}",
        "",
        "Rules: declared actions only; one key per caller (jcomm, RFC 9421); identity only from the",
        "verified signature; JSON Schema + max_bytes per action; 60 s replay window; TLS off-host.",
    ]
    text = "\n".join(lines)
    print(text)
    state = root / ".communication_contract"
    try:
        state.mkdir(exist_ok=True)
        (state / "ACTIVE.md").write_text(text + "\n", encoding="utf-8")
    except OSError:
        print("(could not write .communication_contract/ACTIVE.md)")


def cmd_install(args: argparse.Namespace) -> int:
    engines = tuple(part.strip() for part in args.engines.split(",") if part.strip())
    try:
        result = install_skills(engines=engines, skip_missing=True)
    except ValueError as exc:
        print(f"install-skills: {exc}")
        return 2
    _print_json(result)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="communication-contract")
    parser.add_argument("--version", action="version", version=f"communication_contract {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    detect = sub.add_parser("detect", help="Detect languages, HTTP servers and clients")
    detect.add_argument("path", nargs="?", default=".")
    detect.add_argument("--json", action="store_true")
    detect.set_defaults(func=cmd_detect)

    init = sub.add_parser("init", help="Create communication_contract.json")
    init.add_argument("path", nargs="?", default=".")
    init.add_argument("--force", action="store_true")
    init.set_defaults(func=cmd_init)

    validate = sub.add_parser("validate", help="Validate communication_contract.json and its schemas")
    validate.add_argument("path", nargs="?", default=".")
    validate.set_defaults(func=cmd_validate)

    scan = sub.add_parser("scan", help="Scan the whole project for CM-* findings")
    scan.add_argument("path", nargs="?", default=".")
    scan.add_argument("--json", action="store_true")
    scan.set_defaults(func=cmd_scan)

    gate = sub.add_parser("gate", help="Fail on critical/high findings in changed files or a broken contract")
    gate.add_argument("path", nargs="?", default=".")
    gate.add_argument("--all", action="store_true", help="Gate every file, not only changed ones")
    gate.set_defaults(func=cmd_gate)

    plan = sub.add_parser("plan", help="Migration steps for this project")
    plan.add_argument("path", nargs="?", default=".")
    plan.set_defaults(func=cmd_plan)

    preflight = sub.add_parser("preflight", help="Session summary; writes .communication_contract/ACTIVE.md")
    preflight.add_argument("path", nargs="?", default=".")
    preflight.set_defaults(func=cmd_preflight)

    install = sub.add_parser("install-skills", help="Install skills and always-active rules for coding agents")
    install.add_argument("--engines", default="codex,grok,claude,kimi,antigravity,zcode",
                         help="Comma list from codex, grok, claude, kimi, antigravity, zcode "
                              "(apps that are not installed are skipped)")
    install.set_defaults(func=cmd_install)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.func(args) or 0)
