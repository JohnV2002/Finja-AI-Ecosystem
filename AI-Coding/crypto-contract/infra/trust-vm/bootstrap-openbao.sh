#!/usr/bin/env bash
# ============================================================================
# Project: J. Apps - AI-Coding Tooling
# Module: AI-Coding/crypto-contract / infra/trust-vm/bootstrap-openbao.sh
# Author: J. Apps (JohnV2002 / Sodakiller1)
# Version: 0.7.0
# Description: First configuration after init: audit log, engines, admin policy, orphan admin token, root revoked.
# New in v0.1.0: Token values are piped, never printed; root is revoked by accessor.
# Copyright (c) 2026 J. Apps - Licensed under the MIT License.
# ============================================================================
#
# Run as the admin user (not root) after `bao login` with the initial root token.
#   scp policies/admin.hcl trust-vm:/tmp/admin.hcl
#   tr -d '\r' < bootstrap-openbao.sh | ssh trust-vm 'ADMIN_POLICY_FILE=/tmp/admin.hcl bash -s'
set -euo pipefail
export BAO_ADDR=https://127.0.0.1:8200 BAO_CACERT=/etc/openbao/ca.crt
: "${ADMIN_POLICY_FILE:?path of admin.hcl on the VM}"

if [ "$(bao token lookup -field=policies)" != "[root]" ]; then
    echo "ABORT: current token is not the initial root token (already bootstrapped?)" >&2
    exit 1
fi

echo "==> Audit log rotation (device itself is declared in openbao.hcl)"
sudo tee /etc/logrotate.d/openbao >/dev/null <<'EOF'
/var/log/openbao/audit.log {
    daily
    rotate 90
    compress
    delaycompress
    missingok
    notifempty
    create 0600 openbao openbao
    postrotate
        systemctl reload openbao >/dev/null 2>&1 || true
    endscript
}
EOF
bao audit list | grep -q '^file/' || { echo "ABORT: audit device missing, check openbao.hcl" >&2; exit 1; }

echo "==> Secret engines"
bao secrets list | grep -q '^secret/'  || bao secrets enable -path=secret -version=2 kv
bao secrets list | grep -q '^transit/' || bao secrets enable transit

echo "==> Admin policy"
bao policy write admin "$ADMIN_POLICY_FILE"

echo "==> Orphan admin token (periodic 30 days), swapped in without printing it"
root_accessor="$(bao token lookup -field=accessor)"
bao token create -orphan -policy=admin -period=720h -display-name=trust-admin -field=token \
    | bao login -no-print -
[ "$(bao token lookup -field=policies)" = "[admin default]" ] || { echo "ABORT: admin token not active" >&2; exit 1; }

echo "==> Revoke the initial root token"
bao token revoke -accessor "$root_accessor"

echo "==> Check"
bao audit list
bao secrets list | grep -E '^(secret|transit)/'
bao token lookup -format=json | python3 -c 'import json,sys; d=json.load(sys.stdin)["data"]; print("token policies:", d["policies"], "orphan:", d["orphan"], "period:", d.get("period"))'
echo DONE
