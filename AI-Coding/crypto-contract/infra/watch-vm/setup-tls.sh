#!/usr/bin/env bash
# ============================================================================
# Project: J. Apps - AI-Coding Tooling
# Module: AI-Coding/crypto-contract / infra/watch-vm/setup-tls.sh
# Author: J. Apps (JohnV2002 / Sodakiller1)
# Version: 0.4.0
# Description: TLS server certificate for the watch VM from the J. Apps PKI, renewed weekly.
# New in v0.2.0: PKI role limited to one name, renew-only token, weekly timer on the watch VM.
# Copyright (c) 2026 J. Apps - Licensed under the MIT License.
# ============================================================================
#
# Run from the admin PC (needs the ssh aliases trust-vm and watch-vm, values from the environment):
#   TRUST_ADDR=<trust vm address> WATCH_NAME=watch.japps.internal ROOT_CA=<root ca pem> bash setup-tls.sh
# The renew token goes straight from OpenBao into a root-only file on the watch VM; it is never printed.
set -euo pipefail
: "${TRUST_ADDR:?set TRUST_ADDR, the trust VM address the watch VM can reach}"
: "${WATCH_NAME:?set WATCH_NAME, e.g. watch.japps.internal}"
: "${ROOT_CA:?set ROOT_CA, path to the J. Apps root CA certificate}"

echo "==> PKI role and renew policy on the trust VM"
ssh trust-vm "bash -s" <<EOF
set -euo pipefail
. /etc/profile.d/openbao.sh
bao write pki_int/roles/watch-server allowed_domains="${WATCH_NAME}" allow_bare_domains=true \
    allow_subdomains=false allow_ip_sans=false allow_localhost=false server_flag=true client_flag=false \
    key_type=ec key_bits=384 max_ttl=720h >/dev/null
bao policy write pki-watch-renew - >/dev/null <<'P'
path "pki_int/issue/watch-server" { capabilities = ["update"] }
P
EOF

echo "==> Root CA and renew token on the watch VM"
ssh watch-vm 'sudo install -d -m 0750 -o root -g 65534 /etc/watch-tls && sudo apt-get -y -q install jq >/dev/null'
ssh watch-vm 'sudo tee /etc/watch-tls/root-ca.crt >/dev/null && sudo chmod 0644 /etc/watch-tls/root-ca.crt' < "$ROOT_CA"
ssh trust-vm '. /etc/profile.d/openbao.sh; bao token create -orphan -policy=pki-watch-renew -period=768h -display-name=pki-watch-renew -field=token' \
    | ssh watch-vm 'sudo sh -c "umask 077; cat > /etc/watch-tls/renew.token"'

echo "==> Renew script + weekly timer"
ssh watch-vm "sudo tee /etc/watch-tls/renew.env >/dev/null" <<EOF
TRUST_ADDR=${TRUST_ADDR}
WATCH_NAME=${WATCH_NAME}
EOF
ssh watch-vm 'sudo tee /usr/local/sbin/watch-cert-renew >/dev/null && sudo chmod 0750 /usr/local/sbin/watch-cert-renew' <<'EOF'
#!/usr/bin/env bash
# Issues a fresh watch VM certificate (30 days) and renews the token; called weekly.
set -euo pipefail
. /etc/watch-tls/renew.env
D=/etc/watch-tls
API="https://${TRUST_ADDR}:8200/v1"
hdr="X-Vault-Token: $(cat "$D/renew.token")"
curl -fsS --cacert "$D/root-ca.crt" -H "$hdr" -X POST "$API/auth/token/renew-self" >/dev/null
out=$(curl -fsS --cacert "$D/root-ca.crt" -H "$hdr" -X POST "$API/pki_int/issue/watch-server" \
      -d "{\"common_name\":\"${WATCH_NAME}\",\"ttl\":\"720h\"}")
umask 027
tmp=$(mktemp -d "$D/.new.XXXX")
jq -r '.data.certificate' <<<"$out" > "$tmp/leaf.pem"
jq -r '.data.issuing_ca' <<<"$out" > "$tmp/ca.pem"
jq -r '.data.private_key' <<<"$out" > "$tmp/tls.key"
unset out
openssl verify -CAfile "$D/root-ca.crt" -untrusted "$tmp/ca.pem" "$tmp/leaf.pem" >/dev/null
cat "$tmp/leaf.pem" "$tmp/ca.pem" > "$tmp/tls.crt"
rm -f "$tmp/leaf.pem" "$tmp/ca.pem"
chgrp 65534 "$tmp/tls.crt" "$tmp/tls.key"
chmod 0640 "$tmp/tls.crt" "$tmp/tls.key"
mv -f "$tmp/tls.crt" "$D/tls.crt"
mv -f "$tmp/tls.key" "$D/tls.key"
rmdir "$tmp"
echo "watch certificate renewed for ${WATCH_NAME}"
EOF
ssh watch-vm 'sudo tee /etc/systemd/system/watch-cert-renew.service >/dev/null' <<'EOF'
[Unit]
Description=Renew the watch VM TLS certificate from the J. Apps PKI
Wants=network-online.target
After=network-online.target

[Service]
Type=oneshot
ExecStart=/usr/local/sbin/watch-cert-renew
PrivateTmp=true
NoNewPrivileges=true
ProtectSystem=strict
ReadWritePaths=/etc/watch-tls
EOF
ssh watch-vm 'sudo tee /etc/systemd/system/watch-cert-renew.timer >/dev/null' <<'EOF'
[Unit]
Description=Weekly watch VM certificate renewal

[Timer]
OnCalendar=weekly
RandomizedDelaySec=1h
Persistent=true

[Install]
WantedBy=timers.target
EOF
ssh watch-vm 'sudo systemctl daemon-reload && sudo systemctl enable --now watch-cert-renew.timer >/dev/null 2>&1 && sudo systemctl start watch-cert-renew.service && sudo journalctl -u watch-cert-renew.service -n 1 -o cat'
