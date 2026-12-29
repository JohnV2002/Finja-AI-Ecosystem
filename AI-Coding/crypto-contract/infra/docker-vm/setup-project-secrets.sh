#!/usr/bin/env bash
# ============================================================================
# Project: J. Apps - AI-Coding Tooling
# Module: AI-Coding/crypto-contract / infra/docker-vm/setup-project-secrets.sh
# Author: J. Apps (JohnV2002 / Sodakiller1)
# Version: 0.9.0
# Description: One OpenBao identity per project on the workload VM: AppRole that may read only
#   secret/projects/<project>, usable only from the workload VM's address.
# New in v0.2.0: first version (Security Era phase 3b).
# Copyright (c) 2026 J. Apps - Licensed under the MIT License.
# ============================================================================
#
# Run from the admin PC (ssh aliases trust-vm and docker-vm), values from the environment:
#   PROJECT=<name> DOCKER_VM_IP=<address> TRUST_ADDR=<trust vm address> ROOT_CA=<root ca pem> bash setup-project-secrets.sh
# The secret values themselves are written separately (bao kv put secret/projects/<name>).
# role_id and secret_id go straight from OpenBao into root-only files on the workload VM.
set -euo pipefail
: "${PROJECT:?set PROJECT}"
: "${DOCKER_VM_IP:?set DOCKER_VM_IP}"
: "${TRUST_ADDR:?set TRUST_ADDR}"
: "${ROOT_CA:?set ROOT_CA}"
case "$PROJECT" in *[!a-z0-9-]*|"") echo "PROJECT must be lowercase letters, digits and dashes" >&2; exit 2 ;; esac

echo "==> AppRole project-${PROJECT} (read-only, bound to ${DOCKER_VM_IP})"
ssh trust-vm "bash -s" <<EOF
set -euo pipefail
. /etc/profile.d/openbao.sh
auths=\$(bao auth list -format=json)
case "\$auths" in *'"approle/"'*) ;; *) bao auth enable approle >/dev/null ;; esac
bao policy write project-${PROJECT} - >/dev/null <<'P'
path "secret/data/projects/${PROJECT}" { capabilities = ["read"] }
P
bao write auth/approle/role/project-${PROJECT} token_policies=project-${PROJECT} \
    token_ttl=5m token_max_ttl=10m token_num_uses=3 \
    secret_id_ttl=0 secret_id_num_uses=0 \
    secret_id_bound_cidrs=${DOCKER_VM_IP}/32 token_bound_cidrs=${DOCKER_VM_IP}/32 >/dev/null
EOF

echo "==> Credentials on the workload VM (root-only)"
ssh docker-vm "sudo install -d -m 0700 -o root -g root /etc/japps /etc/japps/approle /etc/japps/approle/${PROJECT} /etc/japps/projects"
ssh docker-vm 'sudo tee /etc/japps/root-ca.crt >/dev/null && sudo chmod 0644 /etc/japps/root-ca.crt' < "$ROOT_CA"
printf 'TRUST_ADDR=%s\n' "$TRUST_ADDR" | ssh docker-vm 'sudo tee /etc/japps/trust.env >/dev/null'
ssh trust-vm ". /etc/profile.d/openbao.sh; bao read -field=role_id auth/approle/role/project-${PROJECT}/role-id" \
    | ssh docker-vm "sudo sh -c 'umask 077; cat > /etc/japps/approle/${PROJECT}/role_id'"
ssh trust-vm ". /etc/profile.d/openbao.sh; bao write -f -field=secret_id auth/approle/role/project-${PROJECT}/secret-id" \
    | ssh docker-vm "sudo sh -c 'umask 077; cat > /etc/japps/approle/${PROJECT}/secret_id'"
echo "done: project-${PROJECT}"
