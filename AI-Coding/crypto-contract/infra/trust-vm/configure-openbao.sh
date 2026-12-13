#!/usr/bin/env bash
# ============================================================================
# Project: J. Apps - AI-Coding Tooling
# Module: AI-Coding/crypto-contract / infra/trust-vm/configure-openbao.sh
# Author: J. Apps (JohnV2002 / Sodakiller1)
# Version: 0.3.0
# Description: Configure OpenBao on the trust VM: raft storage, TLS 1.3 only, LAN-only firewall.
# New in v0.1.0: Bootstrap self-signed ECDSA P-384 cert with IP/DNS SANs (replaced by OpenBao PKI later).
# Copyright (c) 2026 J. Apps - Licensed under the MIT License.
# ============================================================================
#
#   ssh trust-vm 'sudo TRUST_IP=<vm-ip> LAN_CIDR=<lan>/24 bash -s' < configure-openbao.sh
# Refuses to run once OpenBao holds data (no accidental re-init of a live vault).
set -euo pipefail

: "${TRUST_IP:?set TRUST_IP, the VM address clients use}"
: "${LAN_CIDR:?set LAN_CIDR}"
DATA=/opt/openbao/data
TLS=/opt/openbao/tls

if [ -n "$(ls -A "$DATA" 2>/dev/null)" ] && [ "${FORCE_RECONFIG:-0}" != "1" ]; then
    echo "ABORT: $DATA is not empty - OpenBao already holds data" >&2
    exit 1
fi

echo "==> TLS certificate (ECDSA P-384, SAN IP:${TRUST_IP})"
openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:secp384r1 -sha384 -days 730 -nodes \
    -subj "/CN=trust-vm/O=J. Apps" \
    -addext "subjectAltName=DNS:trust-vm,DNS:localhost,IP:${TRUST_IP},IP:127.0.0.1" \
    -addext "keyUsage=critical,digitalSignature" \
    -addext "extendedKeyUsage=serverAuth" \
    -keyout "$TLS/tls.key" -out "$TLS/tls.crt" 2>/dev/null
chown openbao:openbao "$TLS/tls.key" "$TLS/tls.crt"
chmod 600 "$TLS/tls.key"
chmod 644 "$TLS/tls.crt"
install -m 644 "$TLS/tls.crt" /etc/openbao/ca.crt   # public: clients pin this file

echo "==> Configuration"
cat > /etc/openbao/openbao.hcl <<EOF
# Managed by crypto-contract infra/trust-vm/configure-openbao.sh
ui           = true
cluster_name = "japps-trust"
log_level    = "info"
api_addr     = "https://${TRUST_IP}:8200"
cluster_addr = "https://${TRUST_IP}:8201"
# Raft memory-maps its database; mlock would pin it all. Swap is removed by harden.sh instead.
disable_mlock = true

storage "raft" {
  path    = "${DATA}"
  node_id = "trust-1"
}

listener "tcp" {
  address         = "0.0.0.0:8200"
  cluster_address = "0.0.0.0:8201"
  tls_cert_file   = "${TLS}/tls.crt"
  tls_key_file    = "${TLS}/tls.key"
  tls_min_version = "tls13"
}

# Audit devices are config-only in OpenBao 2.x, so no token can switch auditing off.
audit "file" "file" {
  description = "Local audit log, rotated by logrotate"
  options {
    file_path = "/var/log/openbao/audit.log"
    mode      = "0600"
  }
}
EOF
install -d -o openbao -g openbao -m 0750 /var/log/openbao
chown root:openbao /etc/openbao/openbao.hcl
chmod 640 /etc/openbao/openbao.hcl

echo "==> Shell defaults for the bao CLI"
cat > /etc/profile.d/openbao.sh <<'EOF'
export BAO_ADDR=https://127.0.0.1:8200
export BAO_CACERT=/etc/openbao/ca.crt
EOF

echo "==> Firewall: API from the LAN only (8201 cluster port stays closed)"
ufw allow from "$LAN_CIDR" to any port 8200 proto tcp comment 'OpenBao API from LAN'

systemctl enable openbao >/dev/null 2>&1
systemctl restart openbao
sleep 2
BAO_ADDR=https://127.0.0.1:8200 BAO_CACERT=/etc/openbao/ca.crt bao status || true
openssl x509 -in /etc/openbao/ca.crt -noout -fingerprint -sha256
