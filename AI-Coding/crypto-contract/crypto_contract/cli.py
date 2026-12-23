"""
======================================================================
                           Crypto Contract
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  crypto_contract / cli.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 0.9.0
  Description: CLI for detect, init, validate, scan, secrets, gate, plan and preflight.

  New in v0.8.0:
    - plan and preflight name the vetted library per detected language

  New in v0.1.0:
    - All commands; secret values are never printed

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
from .contract import PROFILE, lifecycle_open, load_contract, open_items, validate_contract, write_contract
from .detect import detect_project
from .install_skills import install_skills
from .models import BLOCKING, Finding, SecretFinding
from .scanner import changed_files, library_advice, scan_project
from .secrets_scan import FAILING, scan_secrets


def _print_json(value) -> None:
    print(json.dumps(value, indent=2, ensure_ascii=False))


def _print_findings(findings: list[Finding]) -> None:
    for item in findings:
        print(f"  [{item.severity.upper():<8}] {item.rule}  {item.path}:{item.line}  {item.title}")
        if item.snippet:
            print(f"             {item.snippet}")
        print(f"             fix: {item.fix}")


def _print_secrets(findings: list[SecretFinding], *, show_ok: bool) -> None:
    for item in findings:
        if item.verdict == "ok" and not show_ok:
            continue
        where = f"{item.path}:{item.line}" if item.line else item.path
        print(f"  [{item.verdict.upper():<11}] {where}  {item.name}  - {item.reason}")


def _summary(findings: list[Finding]) -> str:
    counts = Counter(item.severity for item in findings)
    return ", ".join(f"{counts.get(level, 0)} {level}" for level in ("critical", "high", "medium", "low"))


def cmd_detect(args: argparse.Namespace) -> int:
    profile = detect_project(args.path)
    if args.json:
        _print_json(profile.to_dict())
        return 0
    print(f"Project   : {profile.project_id}")
    if profile.exempt:
        print(f"Status    : EXEMPT ({profile.exemption_reason})")
        return 0
    print(f"Contract  : {'present' if profile.contract else 'missing (crypto-contract init .)'}")
    print(f"Languages : {', '.join(profile.languages) or '-'}")
    print(f"Crypto    : {', '.join(profile.crypto_libraries) or '-'}")
    print(f"Data hints: {', '.join(profile.data_store_hints) or '-'}")
    print(f"Env files : {', '.join(profile.env_files) or '-'}")
    print(f"Docker    : {'yes' if profile.docker else 'no'}")
    return 0


def cmd_init(args: argparse.Namespace) -> int:
    profile = detect_project(args.path)
    if profile.exempt:
        print(f"Skipped: {profile.project_id} is Crypto Contract exempt ({profile.exemption_reason}).")
        return 0
    target, written = write_contract(args.path, force=args.force)
    print(f"{'Created' if written else 'Kept'}: {target}")
    if written:
        print(f"Profile {PROFILE}. Decide data.customer_data and complete data.stores before validate passes.")
    return 0


def cmd_validate(args: argparse.Namespace) -> int:
    problems = validate_contract(args.path)
    if problems:
        print("Crypto Contract violations:")
        for problem in problems:
            print(f"  - {problem}")
        return 1
    print(f"OK: crypto_contract.json follows schema 1.0 / {PROFILE}.")
    return 0


def cmd_scan(args: argparse.Namespace) -> int:
    findings = scan_project(args.path, contract=load_contract(args.path))
    if args.json:
        _print_json([item.to_dict() for item in findings])
    else:
        print(f"=== Crypto Contract scan ({PROFILE}) ===")
        print(f"Findings: {_summary(findings)}")
        _print_findings(findings)
    return 1 if any(item.severity in BLOCKING for item in findings) else 0


def cmd_secrets(args: argparse.Namespace) -> int:
    findings = scan_secrets(args.paths)
    if args.json:
        _print_json([item.to_dict() for item in findings])
    else:
        counts = Counter(item.verdict for item in findings)
        print("=== Crypto Contract secrets audit (values are never shown) ===")
        print("Verdicts: " + (", ".join(f"{n} {v}" for v, n in sorted(counts.items())) or "no secrets found"))
        _print_secrets(findings, show_ok=args.all)
    return 1 if any(item.verdict in FAILING for item in findings) else 0


def cmd_gate(args: argparse.Namespace) -> int:
    contract = load_contract(args.path)
    files = None if args.all else changed_files(args.path)
    scope = "all files" if files is None else f"{len(files)} changed file(s)"
    findings = scan_project(args.path, contract=contract, only=files)
    blocking = [item for item in findings if item.severity in BLOCKING]
    print(f"=== Crypto Contract gate ({scope}) ===")
    if contract is not None:
        problems = validate_contract(args.path)
        for problem in problems:
            print(f"  contract: {problem}")
    if blocking:
        _print_findings(blocking)
        print(f"BLOCKED: {len(blocking)} critical/high finding(s).")
        return 1
    print(f"OK ({_summary(findings)}).")
    return 0


def cmd_plan(args: argparse.Namespace) -> int:
    profile = detect_project(args.path)
    if profile.exempt:
        print(f"Crypto plan: skip ({profile.exemption_reason})")
        return 0
    contract = load_contract(args.path)
    findings = scan_project(args.path, contract=contract)
    print(f"=== Crypto plan: {profile.project_id} ({PROFILE}) ===")
    steps = []
    if contract is None:
        steps.append("Run 'crypto-contract init .' and decide data.customer_data.")
    else:
        steps.extend(open_items(contract))
    by_rule = Counter(item.rule for item in findings)
    for rule, count in by_rule.most_common():
        sample = next(item for item in findings if item.rule == rule)
        steps.append(f"{rule} x{count} ({sample.severity}): {sample.title}. {sample.fix}")
    if profile.env_files:
        steps.append("Run 'crypto-contract secrets .' and replace weak or reused values with generated ones.")
    steps.extend(library_advice(profile.languages))
    for number, step in enumerate(steps, start=1):
        print(f"{number}. {step}")
    return 0


def _lifecycle_summary(contract: dict | None) -> str:
    stores = [s for s in ((contract or {}).get("data", {}).get("stores") or []) if isinstance(s, dict)]
    if not stores:
        return "no data stores listed"
    decided = sum(1 for store in stores if not lifecycle_open(store))
    return f"{decided} of {len(stores)} stores decided (retention, erasure, backups)"


def cmd_preflight(args: argparse.Namespace) -> int:
    root = Path(args.path).expanduser().resolve()
    profile = detect_project(root)
    if profile.exempt:
        print(f"crypto-contract preflight: exempt ({profile.exemption_reason})")
        return 0
    if not profile.languages and not profile.env_files:
        print("crypto-contract preflight: skip (not a code project)")
        return 0
    contract = load_contract(root)
    findings = scan_project(root, contract=contract)
    secrets = scan_secrets([root])
    bad_secrets = Counter(item.verdict for item in secrets if item.verdict in FAILING)
    customer = (contract or {}).get("data", {}).get("customer_data")
    lines = [
        f"# Crypto Contract — {profile.project_id}",
        "",
        f"- Profile: {PROFILE}",
        f"- Contract: {'present' if contract else 'MISSING (crypto-contract init .)'}",
        f"- Customer data: {customer if isinstance(customer, bool) else 'UNDECIDED'}",
        f"- Data lifecycle: {_lifecycle_summary(contract)}",
        f"- Key provider: {(contract or {}).get('keys', {}).get('provider', '-')}",
        f"- Scan: {_summary(findings)}",
        "- Secrets: " + (", ".join(f"{n} {v}" for v, n in sorted(bad_secrets.items())) or "no failing verdicts"),
        "",
        "Rules: no custom crypto; OS randomness only; no secrets in code;",
        "TLS 1.3 + X25519MLKEM768; customer data encrypted per data store; values never logged.",
        *(f"- {line}" for line in library_advice(profile.languages)),
    ]
    text = "\n".join(lines)
    print(text)
    state = root / ".crypto_contract"
    try:
        state.mkdir(exist_ok=True)
        (state / "ACTIVE.md").write_text(text + "\n", encoding="utf-8")
    except OSError:
        print("(could not write .crypto_contract/ACTIVE.md)")
    return 0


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
    parser = argparse.ArgumentParser(prog="crypto-contract")
    parser.add_argument("--version", action="version", version=f"crypto_contract {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    detect = sub.add_parser("detect", help="Detect languages, crypto libraries, data stores, env files")
    detect.add_argument("path", nargs="?", default=".")
    detect.add_argument("--json", action="store_true")
    detect.set_defaults(func=cmd_detect)

    init = sub.add_parser("init", help="Create crypto_contract.json (profile pq-hybrid-2026)")
    init.add_argument("path", nargs="?", default=".")
    init.add_argument("--force", action="store_true")
    init.set_defaults(func=cmd_init)

    validate = sub.add_parser("validate", help="Validate crypto_contract.json")
    validate.add_argument("path", nargs="?", default=".")
    validate.set_defaults(func=cmd_validate)

    scan = sub.add_parser("scan", help="Scan the whole project for crypto violations")
    scan.add_argument("path", nargs="?", default=".")
    scan.add_argument("--json", action="store_true")
    scan.set_defaults(func=cmd_scan)

    secrets = sub.add_parser("secrets", help="Audit .env/compose secrets (never prints values)")
    secrets.add_argument("paths", nargs="*", default=["."])
    secrets.add_argument("--all", action="store_true", help="Also list secrets judged ok")
    secrets.add_argument("--json", action="store_true")
    secrets.set_defaults(func=cmd_secrets)

    gate = sub.add_parser("gate", help="Fail on critical/high findings in changed files")
    gate.add_argument("path", nargs="?", default=".")
    gate.add_argument("--all", action="store_true", help="Gate every file, not only changed ones")
    gate.set_defaults(func=cmd_gate)

    plan = sub.add_parser("plan", help="Migration steps for this project")
    plan.add_argument("path", nargs="?", default=".")
    plan.set_defaults(func=cmd_plan)

    preflight = sub.add_parser("preflight", help="Session summary; writes .crypto_contract/ACTIVE.md")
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
    return int(args.func(args))
