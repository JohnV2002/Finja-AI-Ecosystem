#!/usr/bin/env bash
# ============================================================================
# Project: J. Apps - AI-Coding Tooling
# Module: AI-Coding/crypto-contract / infra/trust-vm/setup-pki.sh
# Author: J. Apps (JohnV2002 / Sodakiller1)
# Version: 0.9.0
# Description: Internal PKI in OpenBao (root + intermediate, ECDSA P-384) and auto-renewed server cert.
# New in v0.1.0: CA keys generated inside OpenBao (never exported); 90-day server cert renewed weekly.
# Copyright (c) 2026 J. Apps - Licensed under the MIT License.
# ============================================================================
#
# Run as the admin user (admin token in ~/.vault-token, sudo available):
#   tr -d '\r' < setup-pki.sh | ssh trust-vm 'TRUST_IP=<lan ip> TUNNEL_IP=<wg ip> bash -s'
# Idempotent: existing mounts, issuers and tokens are kept.
set -euo pipefail
: "${TRUST_IP:?}" "${TUNNEL_IP:?}"
export BAO_ADDR=https://127.0.0.1:8200 BAO_CACERT=/etc/openbao/ca.crt
API="https://${TRUST_IP}:8200"
DOMAIN=japps.internal

echo "==> Root CA (pki/, 10 years)"
bao secrets list | grep -q '^pki/' || bao secrets enable -path=pki -max-lease-ttl=87600h pki
if ! bao list -format=json pki/issuers 2>/dev/null | grep -q '"'; then
    bao write -field=issuer_id pki/root/generate/internal common_name="J. Apps Trust Root CA" \
        organization="J. Apps" key_type=ec key_bits=384 ttl=87600h issuer_name=root-2026 >/dev/null
fi
bao write pki/config/urls issuing_certificates="$API/v1/pki/ca" crl_distribution_points="$API/v1/pki/crl" >/dev/null

echo "==> Intermediate CA (pki_int/, 5 years, signed by root)"
bao secrets list | grep -q '^pki_int/' || bao secrets enable -path=pki_int -max-lease-ttl=43800h pki
if ! bao list -format=json pki_int/issuers 2>/dev/null | grep -q '"'; then
    csr="$(bao write -field=csr pki_int/intermediate/generate/internal \
        common_name="J. Apps Trust Intermediate CA" organization="J. Apps" key_type=ec key_bits=384)"
    signed="$(bao write -field=certificate pki/root/sign-intermediate csr="$csr" format=pem_bundle ttl=43800h)"
    bao write pki_int/intermediate/set-signed certificate="$signed" >/dev/null
fi
bao write pki_int/config/urls issuing_certificates="$API/v1/pki_int/ca" crl_distribution_points="$API/v1/pki_int/crl" >/dev/null

echo "==> Roles"
bao write pki_int/roles/trust-server allowed_domains="trust-vm,trust.${DOMAIN},localhost" \
    allow_bare_domains=true allow_subdomains=false allow_ip_sans=true \
    key_type=ec key_bits=384 max_ttl=2160h server_flag=true client_flag=false >/dev/null
# For phase 3: one name per service under the internal domain, at most 30 days.
bao write pki_int/roles/service allowed_domains="$DOMAIN" allow_subdomains=true allow_bare_domains=false \
    allow_ip_sans=true key_type=ec key_bits=384 max_ttl=720h server_flag=true client_flag=true >/dev/null

echo "==> Renewal policy and token (value piped, never printed)"
bao policy write pki-trust-renew - <<'EOF'
path "pki_int/issue/trust-server" { capabilities = ["update"] }
EOF
if ! sudo test -s /etc/openbao/pki-renew.token; then
    bao token create -orphan -policy=pki-trust-renew -period=2160h -display-name=pki-renew -field=token \
        | sudo sh -c 'umask 077; cat > /etc/openbao/pki-renew.token; chown root:root /etc/openbao/pki-renew.token'
fi
printf 'TRUST_IP=%s\nTUNNEL_IP=%s\nDOMAIN=%s\n' "$TRUST_IP" "$TUNNEL_IP" "$DOMAIN" \
    | sudo tee /etc/default/bao-cert-renew >/dev/null

echo "==> Renewal script + monthly timer"
sudo tee /usr/local/sbin/bao-cert-renew >/dev/null <<'EOF'
#!/usr/bin/env bash
# Managed by crypto-contract infra/trust-vm/setup-pki.sh
set -euo pipefail
. /etc/default/bao-cert-renew
export BAO_ADDR=https://127.0.0.1:8200 BAO_CACERT=/etc/openbao/ca.crt
BAO_TOKEN="$(cat /etc/openbao/pki-renew.token)"; export BAO_TOKEN
bao token renew >/dev/null
tls=/opt/openbao/tls
umask 077
bao write -format=json pki_int/issue/trust-server common_name=trust-vm \
    alt_names="trust.${DOMAIN},localhost" ip_sans="${TRUST_IP},${TUNNEL_IP},127.0.0.1" ttl=2160h \
  | python3 -c '
import json, sys
d = json.load(sys.stdin)["data"]
tls = sys.argv[1]
open(tls + "/tls.crt.new", "w").write(d["certificate"].strip() + "\n" + d["issuing_ca"].strip() + "\n")
open(tls + "/tls.key.new", "w").write(d["private_key"].strip() + "\n")
' "$tls"
chown openbao:openbao "$tls/tls.crt.new" "$tls/tls.key.new"
chmod 644 "$tls/tls.crt.new"; chmod 600 "$tls/tls.key.new"
# Root CA is public (unauthenticated endpoint); verify it really is self-signed before trusting it.
curl -fsS --cacert "$BAO_CACERT" "$BAO_ADDR/v1/pki/ca/pem" > /etc/openbao/ca.crt.new
openssl verify -CAfile /etc/openbao/ca.crt.new /etc/openbao/ca.crt.new >/dev/null
openssl verify -CAfile /etc/openbao/ca.crt.new -untrusted <(sed -n '/-----BEGIN/,$p' "$tls/tls.crt.new" | awk 'f; /END CERTIFICATE/{f=1}') "$tls/tls.crt.new" >/dev/null
chmod 644 /etc/openbao/ca.crt.new
mv "$tls/tls.crt.new" "$tls/tls.crt"
mv "$tls/tls.key.new" "$tls/tls.key"
mv /etc/openbao/ca.crt.new /etc/openbao/ca.crt
systemctl reload openbao
sleep 1
openssl x509 -in "$tls/tls.crt" -noout -subject -enddate
EOF
sudo chmod 750 /usr/local/sbin/bao-cert-renew

sudo tee /etc/systemd/system/bao-cert-renew.service >/dev/null <<'EOF'
[Unit]
Description=Renew the OpenBao server certificate from its own PKI
After=openbao.service

[Service]
Type=oneshot
ExecStart=/usr/local/sbin/bao-cert-renew
EOF
sudo tee /etc/systemd/system/bao-cert-renew.timer >/dev/null <<'EOF'
[Unit]
Description=Weekly OpenBao server certificate renewal (cert lives 90 days, token max 32 days)

[Timer]
OnCalendar=weekly
RandomizedDelaySec=1h
Persistent=true

[Install]
WantedBy=timers.target
EOF
sudo systemctl daemon-reload
sudo systemctl enable bao-cert-renew.timer >/dev/null 2>&1
sudo systemctl start bao-cert-renew.timer

echo "==> First issuance"
sudo systemctl start bao-cert-renew.service
sudo journalctl -u bao-cert-renew --since "-2min" --no-pager -o cat | grep -E 'subject|notAfter|Failed|rror' || true
echo DONE
