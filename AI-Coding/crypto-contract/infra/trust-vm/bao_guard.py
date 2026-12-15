#!/usr/bin/env python3
"""
======================================================================
                           Crypto Contract
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  infra/trust-vm / bao_guard.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 0.6.0
  Description: Read-only OpenBao guard: project isolation, config drift and
               published security advisories, checked independently of OpenBao.

  New in v0.3.0:
    - Policy rules: every project-* policy reads exactly its own secret,
      no other policy gets sys/auth/identity write, sudo or key import
    - Drift against a reviewed baseline (version, auth/secret/audit mounts,
      raft peers, policy texts, AppRole roles); ACME, TLS listeners and the
      unauthenticated root/rekey endpoints checked on every run
    - GitHub security advisories matched against the running server version
    - File locations fixed under the home directory (overrides only via environment, inside home)

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License.

======================================================================
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import ssl
import sys
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path

ADVISORY_URL = "https://api.github.com/repos/openbao/openbao/security-advisories?per_page=100"
CORE_PACKAGES = {
    "openbao",
    "github.com/openbao/openbao",
    "github.com/openbao/openbao/v2",
    "github.com/openbao/openbao/sdk/v2",
}
PLUGIN_PREFIX = "github.com/openbao/openbao-plugins/"
PROJECT_KV_PATH = "secret/data/projects/{name}"
# Read-only sys paths a non-privileged policy may hold (renewal, health, backup).
SAFE_SYS_READ = {"sys/health", "sys/storage/raft/snapshot", "sys/capabilities-self", "sys/leases/renew"}
WRITE_CAPS = {"create", "update", "delete", "patch", "sudo"}
MAX_APPROLE_TTL = 3600
EXIT_OK, EXIT_FINDINGS, EXIT_UNCHECKED = 0, 1, 2


@dataclass(frozen=True)
class Finding:
    rule: str
    severity: str  # high | medium | low
    subject: str
    message: str


class GuardUnchecked(Exception):
    """A check could not run; the result is "unchecked", never "ok"."""


# --------------------------------------------------------------------------
# Policy parsing (HCL subset used by OpenBao policies, or JSON policies)
# --------------------------------------------------------------------------

def _strip_comments(text: str) -> str:
    out, i, n, quote = [], 0, len(text), False
    while i < n:
        ch = text[i]
        if quote:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            quote = ch != '"'
        elif ch == '"':
            quote = True
            out.append(ch)
        elif ch == "#" or text.startswith("//", i):
            while i < n and text[i] != "\n":
                i += 1
            continue
        elif text.startswith("/*", i):
            end = text.find("*/", i + 2)
            i = n if end < 0 else end + 2
            continue
        else:
            out.append(ch)
        i += 1
    return "".join(out)


def parse_policy(text: str) -> dict[str, dict]:
    """Return {path: {"capabilities": [...], "extra": bool}}; raises ValueError if unparsable."""
    stripped = text.strip()
    if stripped.startswith("{"):
        data = json.loads(stripped).get("path", {})
        return {p: {"capabilities": list(v.get("capabilities", [])),
                    "extra": any(k != "capabilities" for k in v)} for p, v in data.items()}
    src = _strip_comments(text)
    rules: dict[str, dict] = {}
    pos = 0
    head = re.compile(r'\s*path\s+"([^"]+)"\s*\{')
    while True:
        while pos < len(src) and src[pos].isspace():
            pos += 1
        if pos >= len(src):
            return rules
        match = head.match(src, pos)
        if not match:
            raise ValueError(f"unexpected policy content at offset {pos}")
        depth, i = 1, match.end()
        while i < len(src) and depth:
            depth += {"{": 1, "}": -1}.get(src[i], 0)
            i += 1
        if depth:
            raise ValueError("unbalanced braces in policy")
        body = src[match.end():i - 1]
        caps_match = re.search(r"capabilities\s*=\s*\[([^\]]*)\]", body)
        caps = re.findall(r'"([^"]+)"', caps_match.group(1)) if caps_match else []
        rest = body.replace(caps_match.group(0), "") if caps_match else body
        rules[match.group(1)] = {"capabilities": caps, "extra": bool(rest.strip())}
        pos = i


def policy_hash(text: str) -> str:
    normalized = "\n".join(line.rstrip() for line in text.strip().splitlines())
    return hashlib.sha256(normalized.encode()).hexdigest()


def check_policies(policies: dict[str, str], privileged: set[str]) -> list[Finding]:
    findings: list[Finding] = []
    for name, text in sorted(policies.items()):
        if name in privileged or name in {"root", "default"}:
            continue
        try:
            rules = parse_policy(text)
        except ValueError as err:  # includes json.JSONDecodeError
            findings.append(Finding("BG-POLICY-PARSE", "high", name, f"policy cannot be checked: {err}"))
            continue
        if name.startswith("project-"):
            own = PROJECT_KV_PATH.format(name=name.removeprefix("project-"))
            if set(rules) != {own}:
                findings.append(Finding("BG-ISOLATION", "high", name,
                                        f"must grant exactly '{own}', grants {sorted(rules)}"))
            elif set(rules[own]["capabilities"]) != {"read"} or rules[own]["extra"]:
                findings.append(Finding("BG-ISOLATION", "high", name,
                                        f"own secret must be read-only, has {rules[own]['capabilities']}"))
            continue
        for path, rule in rules.items():
            caps = set(rule["capabilities"])
            if "deny" in caps:
                continue
            reason = _dangerous(path, caps)
            if reason:
                findings.append(Finding("BG-PRIVILEGED", "high", name, f"{path}: {reason}"))
    return findings


def _dangerous(path: str, caps: set[str]) -> str | None:
    if "sudo" in caps:
        return "sudo capability"
    if re.search(r"(^|/)transit/(keys/[^/]+/import|restore)", path) or path.startswith("transit/keys/+/import"):
        return "transit key import/restore"
    if "*" in path or "+" in path:
        if path.startswith(("secret/", "sys/", "auth/", "identity/", "transit/")):
            return "wildcard on a sensitive mount"
    if path.startswith("sys/"):
        if caps & WRITE_CAPS:
            return "write access to sys/"
        if path not in SAFE_SYS_READ:
            return "sys/ path outside the read-only allowlist"
    if path.startswith(("auth/", "identity/")) and caps & WRITE_CAPS:
        return "write access to auth/identity"
    return None


def check_approle(roles: dict[str, dict]) -> list[Finding]:
    findings = []
    for name, role in sorted(roles.items()):
        policies = sorted(set(role.get("token_policies") or []) | set(role.get("policies") or []))
        if name.startswith("project-") and policies != [name]:
            findings.append(Finding("BG-APPROLE", "high", name, f"token policies must be ['{name}'], are {policies}"))
        if not role.get("secret_id_bound_cidrs") or not role.get("token_bound_cidrs"):
            findings.append(Finding("BG-APPROLE", "medium", name, "SecretID and token must be CIDR-bound"))
        for key in ("token_ttl", "token_max_ttl"):
            value = int(role.get(key) or 0)
            if value == 0 or value > MAX_APPROLE_TTL:
                findings.append(Finding("BG-APPROLE", "medium", name,
                                        f"{key} must be 1..{MAX_APPROLE_TTL}s, is {value}"))
    return findings


# --------------------------------------------------------------------------
# Advisories
# --------------------------------------------------------------------------

def parse_version(value: str) -> tuple[int, int, int] | None:
    match = re.match(r"\s*v?(\d+)\.(\d+)(?:\.(\d+))?", value)
    return (int(match.group(1)), int(match.group(2)), int(match.group(3) or 0)) if match else None


def advisory_status(version: tuple[int, int, int], vulnerable_range: str, patched: str) -> str:
    """'affected', 'not_affected' or 'review' for one vulnerability entry."""
    lower = []
    for part in (vulnerable_range or "").split(","):
        match = re.match(r"\s*(>=|>)\s*(\S+)", part)
        if match and (bound := parse_version(match.group(2))):
            lower.append((match.group(1), bound))
    for op, bound in lower:
        if version < bound or (op == ">" and version == bound):
            return "not_affected"
    fixes = sorted(v for v in (parse_version(p) for p in (patched or "").split(",")) if v)
    if not fixes:
        uppers = [parse_version(m) for m in re.findall(r"<=?\s*([v\d.]+)", vulnerable_range or "")]
        uppers = [u for u in uppers if u]
        if uppers and version > max(uppers):
            return "not_affected"
        return "affected"  # no fixed release published
    same_line = [f for f in fixes if f[:2] == version[:2]]
    if same_line:
        return "affected" if version < min(same_line) else "not_affected"
    if version > fixes[-1]:
        return "not_affected"
    if version < fixes[0]:
        return "affected"
    return "review"


def check_advisories(advisories: list[dict], version: tuple[int, int, int], mounted_types: set[str]) -> list[Finding]:
    findings = []
    for adv in advisories:
        if adv.get("withdrawn_at"):
            continue
        ghsa, severity = adv.get("ghsa_id", "?"), (adv.get("severity") or "unknown").lower()
        worst = None
        for vuln in adv.get("vulnerabilities") or []:
            name = ((vuln.get("package") or {}).get("name") or "").lower()
            if name.startswith(PLUGIN_PREFIX):
                if name.rsplit("/", 1)[-1] not in mounted_types:
                    continue
                status = "review"  # plugins carry their own version numbers; the server version says nothing
            elif name in CORE_PACKAGES:
                status = advisory_status(version, vuln.get("vulnerable_version_range") or "",
                                         vuln.get("patched_versions") or "")
            else:
                continue
            if status == "affected" or (status == "review" and worst is None):
                worst = status
        if worst:
            sev = "high" if severity in {"critical", "high"} and worst == "affected" else "medium"
            label = "affects the running version" if worst == "affected" else "needs a manual version check"
            findings.append(Finding("BG-ADVISORY", sev, ghsa, f"{severity}: {label}: {adv.get('summary', '')[:120]}"))
    return findings


def fetch_advisories(timeout: float = 20.0) -> list[dict]:
    url, items = ADVISORY_URL, []
    while url:
        req = urllib.request.Request(  # noqa: S310 - url is the fixed https advisory URL or its https next link
            url, headers={"Accept": "application/vnd.github+json", "User-Agent": "bao-guard"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - fixed https URL
                items.extend(json.load(resp))
                links = resp.headers.get("Link") or ""
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as err:
            raise GuardUnchecked(f"advisories not reachable: {type(err).__name__}") from err
        nxt = re.search(r'<([^>]+)>;\s*rel="next"', links)
        url = nxt.group(1) if nxt and nxt.group(1).startswith("https://api.github.com/") else ""
    return items


# --------------------------------------------------------------------------
# OpenBao state
# --------------------------------------------------------------------------

class Bao:
    def __init__(self, addr: str, cacert: str, token: str, timeout: float = 10.0):
        self.addr, self.token, self.timeout = addr.rstrip("/"), token, timeout
        self.ctx = ssl.create_default_context(cafile=cacert)
        self.ctx.minimum_version = ssl.TLSVersion.TLSv1_2

    def call(self, method: str, path: str, auth: bool = True) -> tuple[int, dict]:
        req = urllib.request.Request(f"{self.addr}/v1/{path}", method=method)  # noqa: S310 - https BAO_ADDR
        if auth:
            req.add_header("X-Vault-Token", self.token)
        if method in {"LIST", "POST"}:
            req.data = b"{}" if method == "POST" else None
        try:
            with urllib.request.urlopen(req, context=self.ctx, timeout=self.timeout) as resp:  # noqa: S310
                body = resp.read()
                return resp.status, json.loads(body) if body else {}
        except urllib.error.HTTPError as err:
            return err.code, {}
        except (urllib.error.URLError, TimeoutError) as err:
            raise GuardUnchecked(f"OpenBao not reachable: {type(err).__name__}") from err

    def get(self, path: str, method: str = "GET") -> dict:
        status, body = self.call(method, path)
        if status != 200:
            raise GuardUnchecked(f"{method} {path} returned {status}")
        return body.get("data", body) if isinstance(body.get("data"), dict) else body


def collect_state(bao: Bao) -> dict:
    bao.get("auth/token/renew-self", "POST")  # periodic token: renewing is the keep-alive
    health_status, health = bao.call("GET", "sys/health", auth=False)
    if health_status not in (200, 429, 473):
        raise GuardUnchecked(f"sys/health returned {health_status}")
    policies = {}
    for name in bao.get("sys/policies/acl", "LIST").get("keys", []):
        if name != "root":
            policies[name] = bao.get(f"sys/policies/acl/{name}").get("policy", "")
    auth = {k: v["type"] for k, v in bao.get("sys/auth").items() if isinstance(v, dict) and "type" in v}
    mounts = {k: v["type"] for k, v in bao.get("sys/mounts").items() if isinstance(v, dict) and "type" in v}
    audit = {k: v["type"] for k, v in bao.get("sys/audit").items() if isinstance(v, dict) and "type" in v}
    roles = {}
    if "approle/" in auth:
        status, body = bao.call("LIST", "auth/approle/role")
        for role in (body.get("data") or {}).get("keys", []) if status == 200 else []:
            roles[role] = bao.get(f"auth/approle/role/{role}")
    acme = {}
    for path, kind in mounts.items():
        if kind == "pki":
            status, body = bao.call("GET", f"{path}config/acme")
            acme[path] = bool((body.get("data") or {}).get("enabled")) if status == 200 else None
    servers = bao.get("sys/storage/raft/configuration").get("config", {}).get("servers", [])
    sanitized = bao.get("sys/config/state/sanitized")
    unauth = {p: bao.call("GET", p, auth=False)[0] for p in ("sys/generate-root/attempt", "sys/rekey/init")}
    return {
        "version": health.get("version", ""), "sealed": health.get("sealed"), "standby": health.get("standby"),
        "policies": policies, "auth": auth, "mounts": mounts, "audit": audit, "approle_roles": roles,
        "acme": acme, "raft_peers": len(servers), "listeners": sanitized.get("listeners") or [],
        "unauth_endpoints": unauth,
    }


def baseline_from(state: dict, privileged: list[str]) -> dict:
    return {
        "version": state["version"], "auth": state["auth"], "mounts": state["mounts"], "audit": state["audit"],
        "raft_peers": state["raft_peers"], "approle_roles": sorted(state["approle_roles"]),
        "policies": {n: policy_hash(t) for n, t in sorted(state["policies"].items())},
        "privileged_policies": sorted(privileged),
    }


def check_state(state: dict, baseline: dict | None) -> list[Finding]:
    f: list[Finding] = []
    if state["sealed"] or state["standby"]:
        f.append(Finding("BG-SEAL", "high", "server", f"sealed={state['sealed']} standby={state['standby']}"))
    for path, code in state["unauth_endpoints"].items():
        if code == 200:
            f.append(Finding("BG-UNAUTH", "high", path, "unauthenticated endpoint is enabled"))
    for path, enabled in state["acme"].items():
        if enabled:
            f.append(Finding("BG-ACME", "medium", path, "ACME is enabled"))
    for listener in state["listeners"]:
        cfg = listener.get("config") or {}
        if str(cfg.get("tls_disable", "")).lower() in {"true", "1"}:
            f.append(Finding("BG-LISTENER", "high", str(cfg.get("address", "?")), "listener without TLS"))
    if not state["audit"]:
        f.append(Finding("BG-AUDIT", "high", "audit", "no audit device enabled"))
    privileged = set((baseline or {}).get("privileged_policies", ["admin", "bao-guard"]))
    f += check_policies(state["policies"], privileged)
    f += check_approle(state["approle_roles"])
    if baseline is None:
        return f
    if state["version"] != baseline["version"]:
        f.append(Finding("BG-VERSION", "medium", "server",
                         f"version {state['version']} differs from baseline {baseline['version']}"))
    for key, rule in (("auth", "BG-AUTH"), ("mounts", "BG-MOUNTS"), ("audit", "BG-AUDIT")):
        f += _diff_map(rule, key, baseline[key], state[key])
    if state["raft_peers"] != baseline["raft_peers"]:
        f.append(Finding("BG-RAFT", "medium", "raft",
                         f"{state['raft_peers']} peers, baseline {baseline['raft_peers']}"))
    current = {n: policy_hash(t) for n, t in state["policies"].items()}
    f += _diff_map("BG-POLICY", "policy", baseline["policies"], current)
    added = sorted(set(state["approle_roles"]) - set(baseline["approle_roles"]))
    removed = sorted(set(baseline["approle_roles"]) - set(state["approle_roles"]))
    if added or removed:
        f.append(Finding("BG-APPROLE", "medium", "approle", f"roles added {added}, removed {removed}"))
    return f


def _diff_map(rule: str, what: str, old: dict, new: dict) -> list[Finding]:
    out = []
    for key in sorted(set(old) | set(new)):
        if key not in new:
            out.append(Finding(rule, "medium", key, f"{what} removed since baseline"))
        elif key not in old:
            out.append(Finding(rule, "high", key, f"{what} added since baseline"))
        elif old[key] != new[key]:
            out.append(Finding(rule, "high", key, f"{what} changed since baseline"))
    return out


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def guard_path(env: str, default: str) -> Path:
    """Fixed file locations; an override via environment must stay inside the user's home."""
    home = Path.home().resolve()
    path = (home / (os.environ.get(env) or default)).resolve()
    if not path.is_relative_to(home):
        raise GuardUnchecked(f"{env} must point inside the home directory")
    return path


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Read-only OpenBao guard (isolation, drift, advisories).")
    ap.add_argument("--write-baseline", action="store_true", help="record the current state as reviewed baseline")
    ap.add_argument("--privileged", default="admin,bao-guard",
                    help="comma-separated policies exempt from the privilege rules (baseline only)")
    ap.add_argument("--no-advisories", action="store_true")
    args = ap.parse_args(argv)

    findings: list[Finding] = []
    unchecked: list[str] = []
    state_file = Path.home() / ".local/state/bao-guard/last.json"
    try:
        state_file = guard_path("BAO_GUARD_STATE", ".local/state/bao-guard/last.json")
        baseline_path = guard_path("BAO_GUARD_BASELINE", ".config/bao-guard/baseline.json")
        token = guard_path("BAO_GUARD_TOKEN_FILE", ".config/bao-guard/token").read_text().strip()
        bao = Bao(os.environ.get("BAO_ADDR", "https://127.0.0.1:8200"),
                  os.environ.get("BAO_CACERT", "/etc/openbao/ca.crt"), token)
        state = collect_state(bao)
    except (OSError, GuardUnchecked) as err:
        print(f"bao-guard: UNCHECKED: {err}", file=sys.stderr)
        _write_state(state_file, "unchecked", [], [str(err)])
        return EXIT_UNCHECKED

    if args.write_baseline:
        hard = [x for x in check_state(state, None) if x.severity == "high"]
        for x in hard:
            print(f"refusing baseline: [{x.rule}] {x.subject}: {x.message}", file=sys.stderr)
        if hard:
            return EXIT_FINDINGS
        privileged = [p.strip() for p in args.privileged.split(",") if p.strip()]
        data = baseline_from(state, privileged)
        baseline_path.parent.mkdir(parents=True, exist_ok=True)
        baseline_path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
        print(f"baseline written: version {data['version']}, {len(data['policies'])} policies, "
              f"{len(data['approle_roles'])} AppRole roles, auth {sorted(data['auth'])}, "
              f"mounts {sorted(data['mounts'])}, audit {sorted(data['audit'])}, raft peers {data['raft_peers']}")
        return EXIT_OK

    baseline = None
    try:
        baseline = json.loads(baseline_path.read_text())
    except (OSError, json.JSONDecodeError) as err:
        unchecked.append(f"no usable baseline ({type(err).__name__}); drift not checked")
    findings += check_state(state, baseline)

    if not args.no_advisories:
        version = parse_version(state["version"])
        try:
            if version is None:
                raise GuardUnchecked(f"unknown server version {state['version']!r}")
            types = set(state["auth"].values()) | set(state["mounts"].values())
            findings += check_advisories(fetch_advisories(), version, types)
        except GuardUnchecked as err:
            unchecked.append(str(err))

    if findings:
        status = "findings"
    elif unchecked:
        status = "unchecked"
    else:
        status = "ok"
    for x in findings:
        print(f"[{x.severity.upper()}] {x.rule} {x.subject}: {x.message}")
    for note in unchecked:
        print(f"[UNCHECKED] {note}")
    print(f"bao-guard: {status} (server {state['version']}, {len(findings)} findings, {len(unchecked)} unchecked)")
    _write_state(state_file, status, findings, unchecked)
    return {"ok": EXIT_OK, "findings": EXIT_FINDINGS}.get(status, EXIT_UNCHECKED)


def _write_state(path: str | Path, status: str, findings: list[Finding], unchecked: list[str]) -> None:
    target = Path(path)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps({"status": status, "findings": [asdict(x) for x in findings],
                                      "unchecked": unchecked}, indent=2) + "\n")
    except OSError as err:  # the summary file is a convenience; stdout and exit code stay authoritative
        print(f"bao-guard: state file not written ({type(err).__name__})", file=sys.stderr)


if __name__ == "__main__":
    sys.exit(main())
