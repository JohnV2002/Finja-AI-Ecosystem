#!/usr/bin/env bash
# ============================================================================
# Project: J. Apps - AI-Coding Tooling
# Module: AI-Coding/communication-contract / scripts/comm-keys.sh
# Author: J. Apps (JohnV2002 / Sodakiller1)
# Version: 0.4.0
# Description: Caller keys in OpenBao (keys.provider = openbao): create, rotate, list and
#   hand them to a pipe. OpenBao is the only source; hosts get rendered copies.
# New in v0.4.0: first version.
# Copyright (c) 2026 J. Apps - Licensed under the MIT License.
# ============================================================================
# Runs on the admin PC. The OpenBao CLI and an admin token live on the trust VM (ssh alias,
# override with TRUST_SSH). Keys are 32 bytes from the trust VM's OS random source, base64url,
# stored as one field per caller in kv secret/comm/<receiver>. Values are never printed to a
# terminal: receiver-env and caller-key refuse unless stdout is a pipe or a file.
#
#   comm-keys.sh ensure       <receiver> <caller>...  create the keys that are missing
#   comm-keys.sh rotate       <receiver> <caller>     replace one caller's key (old one stays as a kv version)
#   comm-keys.sh list         <receiver>              caller ids only
#   comm-keys.sh receiver-env <receiver> [PREFIX_]    JCOMM_KEY_<CALLER>=<key> lines for the receiver host
#   comm-keys.sh caller-key   <receiver> <caller>     one caller's key, for that caller's host
#
# Example (receiver on host A, caller on host B, both root-only files):
#   comm-keys.sh receiver-env msr-bot | ssh host-a 'umask 077; cat > /opt/app/comm.env'
#   comm-keys.sh caller-key msr-bot msr-lobby | ssh host-b 'umask 077; { printf MSR_BOT_KEY=; cat; } > ~/.config/app/lobby.env'
set -euo pipefail
TRUST_SSH="${TRUST_SSH:-trust-vm}"
ID='^[a-z][a-z0-9-]{1,62}$'

usage() { sed -n '/^#   comm-keys.sh ensure/,/^#   comm-keys.sh caller-key/p' "$0" | sed 's/^#   //' >&2; exit 2; }
valid_id() { [[ "$1" =~ $ID ]] || { echo "comm-keys: not a service id: $1" >&2; exit 2; }; }
no_terminal() { [ -t 1 ] && { echo "comm-keys: refusing to print keys to a terminal; pipe the output" >&2; exit 2; }; return 0; }

cmd="${1:-}"; shift || true
case "$cmd" in
    ensure) [ $# -ge 2 ] || usage ;;
    rotate|caller-key) [ $# -eq 2 ] || usage ;;
    list) [ $# -eq 1 ] || usage ;;
    receiver-env) [ $# -ge 1 ] && [ $# -le 2 ] || usage
        prefix="${2:-JCOMM_KEY_}"
        [[ "$prefix" =~ ^[A-Z][A-Z0-9_]*_$ ]] || { echo "comm-keys: bad prefix" >&2; exit 2; }
        valid_id "$1"
        set -- "$1" "$prefix" ;;
    *) usage ;;
esac
[ "$cmd" = receiver-env ] || for arg in "$@"; do valid_id "$arg"; done
case "$cmd" in receiver-env|caller-key) no_terminal ;; esac

# Arguments are checked above, so they are safe inside the remote command line.
ssh -o BatchMode=yes "$TRUST_SSH" "set -a; . /etc/profile.d/openbao.sh; set +a; python3 -I - $cmd $*" <<'PY'
import base64, json, secrets, subprocess, sys

cmd, receiver, *rest = sys.argv[1:]
path = f"comm/{receiver}"


def bao(*args, data=None):
    return subprocess.run(["bao", *args], input=data, capture_output=True, text=True)


def fail(what, result):
    first = (result.stderr.strip().splitlines() or ["no output"])[-1][:200]
    sys.exit(f"comm-keys: {what} secret/{path} failed: {first}")


def load():
    result = bao("kv", "get", "-format=json", "-mount=secret", path)
    if result.returncode != 0:
        if "No value found" in result.stderr:
            return {}
        fail("reading", result)
    return json.loads(result.stdout)["data"]["data"]


def store(keys):
    result = bao("kv", "put", "-mount=secret", path, "-", data=json.dumps(keys))
    if result.returncode != 0:
        fail("writing", result)


def new_key():
    return base64.urlsafe_b64encode(secrets.token_bytes(32)).decode().rstrip("=")


keys = load()
if cmd == "ensure":
    created = [c for c in rest if c not in keys]
    for caller in created:
        keys[caller] = new_key()
    if created:
        store(keys)
    print(f"secret/{path}: created {', '.join(created) or 'none'}; kept {', '.join(sorted(set(rest) - set(created))) or 'none'}",
          file=sys.stderr)
elif cmd == "rotate":
    keys[rest[0]] = new_key()
    store(keys)
    print(f"secret/{path}: rotated {rest[0]}; deliver it to both sides now", file=sys.stderr)
elif cmd == "list":
    print("\n".join(sorted(keys)) or "(none)")
elif cmd == "receiver-env":
    if not keys:
        sys.exit(f"comm-keys: secret/{path} holds no keys")
    for caller in sorted(keys):
        print(f"{rest[0]}{caller.upper().replace('-', '_')}={keys[caller]}")
elif cmd == "caller-key":
    if rest[0] not in keys:
        sys.exit(f"comm-keys: secret/{path} has no key for {rest[0]}")
    sys.stdout.write(keys[rest[0]])
PY
