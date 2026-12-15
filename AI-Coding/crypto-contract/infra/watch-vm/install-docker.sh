#!/usr/bin/env bash
# ============================================================================
# Project: J. Apps - AI-Coding Tooling
# Module: AI-Coding/crypto-contract / infra/watch-vm/install-docker.sh
# Author: J. Apps (JohnV2002 / Sodakiller1)
# Version: 0.6.0
# Description: Docker Engine for the Debian 13 watch and workload VMs, from Docker's signed apt repo.
# New in v0.2.0: pinned repo key fingerprint, hardened daemon.json, ADMIN_USER not in the docker group,
#   optional DOCKER_USERNS_REMAP=1 (container root is an unprivileged host user; workload VM).
#   The key download is HTTPS-only, also after redirects.
# Copyright (c) 2026 J. Apps - Licensed under the MIT License.
# ============================================================================
#
# Run as root on the VM after harden.sh:
#   ssh watch-vm 'sudo DOCKER_ADDRESS_POOL=<private /16 for container networks> bash -s' < install-docker.sh
# DOCKER_ADDRESS_POOL is optional; set it when Docker's default ranges collide with the LAN.
# DOCKER_USERNS_REMAP=1 maps container root to the unprivileged dockremap user. Idempotent.
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
step() { printf '\n==> %s\n' "$*"; }

# Docker's published release key (https://docs.docker.com/engine/install/debian/)
KEY_FPR="9DC858229FC7DD38854AE2D88D81803C0EBFCD88"
KEYRING=/etc/apt/keyrings/docker.asc

step "Docker apt repository (key fingerprint pinned)"
install -m 0755 -d /etc/apt/keyrings
tmp=$(mktemp)
# HTTPS only, also after redirects (the fingerprint check below is the second line of defence).
curl --proto '=https' --proto-redir '=https' --tlsv1.2 -fsSL https://download.docker.com/linux/debian/gpg -o "$tmp"
got=$(gpg --show-keys --with-colons "$tmp" | awk -F: '/^fpr:/{print $10; exit}')
if [ "$got" != "$KEY_FPR" ]; then
    echo "Docker key fingerprint mismatch: $got" >&2
    rm -f "$tmp"
    exit 1
fi
install -m 0644 "$tmp" "$KEYRING"
rm -f "$tmp"
. /etc/os-release
cat > /etc/apt/sources.list.d/docker.sources <<EOF
Types: deb
URIs: https://download.docker.com/linux/debian
Suites: ${VERSION_CODENAME}
Components: stable
Signed-By: ${KEYRING}
EOF

step "Docker Engine + compose plugin"
apt-get update -q
apt-get -y -q install docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin

step "Daemon hardening"
mkdir -p /etc/docker
pools=""
if [ -n "${DOCKER_ADDRESS_POOL:-}" ]; then
    pools=$(printf ',\n  "default-address-pools": [ { "base": "%s", "size": 24 } ]' "$DOCKER_ADDRESS_POOL")
fi
if [ "${DOCKER_USERNS_REMAP:-0}" = "1" ]; then
    pools="${pools}$(printf ',\n  "userns-remap": "default"')"
fi
cat > /etc/docker/daemon.json <<EOF
{
  "no-new-privileges": true,
  "live-restore": true,
  "log-driver": "local",
  "log-opts": { "max-size": "10m", "max-file": "3" }${pools}
}
EOF
systemctl enable docker >/dev/null
systemctl restart docker

step "Summary"
docker version --format 'engine {{.Server.Version}}, compose '"$(docker compose version --short)"
echo "Admin users are NOT added to the docker group (that would be root without sudo)."
