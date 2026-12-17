#!/usr/bin/env bash
# ============================================================================
# Project: J. Apps - AI-Coding Tooling
# Module: AI-Coding/crypto-contract / infra/trust-vm/setup-bao-guard.sh
# Author: J. Apps (JohnV2002 / Sodakiller1)
# Version: 0.7.0
# Description: Installs bao_guard.py as a daily user timer with its own read-only token.
# New in v0.3.0: bao-guard policy, orphan periodic token (piped, never printed), reviewed baseline, user timer.
# Copyright (c) 2026 J. Apps - Licensed under the MIT License.
# ============================================================================
#
# Run as the admin user (admin token in ~/.vault-token, lingering enabled; no sudo needed).
# Copy bao_guard.py and policies/bao-guard.hcl into ~/bao-guard-src first, then:
#   tr -d '\r' < setup-bao-guard.sh | ssh trust-vm 'bash -s'
# Re-running updates script, policy and units; the token and baseline are kept.
# After a deliberate change (upgrade, new project) review it and re-baseline:
#   ~/.local/lib/bao-guard/bao_guard.py --write-baseline
set -euo pipefail
export BAO_ADDR=https://127.0.0.1:8200 BAO_CACERT=/etc/openbao/ca.crt
SRC="${BAO_GUARD_SRC:-$HOME/bao-guard-src}"
LIB="$HOME/.local/lib/bao-guard"
CONF="$HOME/.config/bao-guard"
UNITS="$HOME/.config/systemd/user"

echo "==> Script and policy"
install -d -m 0700 "$LIB" "$CONF" "$HOME/.local/state/bao-guard"
install -m 0700 "$SRC/bao_guard.py" "$LIB/bao_guard.py"
bao policy write bao-guard "$SRC/bao-guard.hcl" >/dev/null

echo "==> Token (orphan, periodic 7 d, renewed by every run)"
if [[ ! -s "$CONF/token" ]]; then
    ( umask 077
      bao token create -orphan -policy=bao-guard -period=168h -display-name=bao-guard \
          -field=token > "$CONF/token.new" )
    mv "$CONF/token.new" "$CONF/token"
fi

echo "==> Baseline"
if [[ ! -s "$CONF/baseline.json" ]]; then
    python3 -I "$LIB/bao_guard.py" --write-baseline
else
    echo "kept existing baseline"
fi

echo "==> User timer"
install -d "$UNITS"
cat > "$UNITS/bao-guard.service" <<EOF
# J. Apps crypto-contract 0.7.0 - read-only OpenBao guard
[Unit]
Description=OpenBao guard (isolation, drift, advisories)

[Service]
Type=oneshot
Environment=BAO_ADDR=$BAO_ADDR BAO_CACERT=$BAO_CACERT
ExecStart=/usr/bin/python3 -I $LIB/bao_guard.py
# exit 1 = findings, 2 = unchecked: both leave the unit failed so they stay visible
NoNewPrivileges=yes
PrivateTmp=yes
EOF
cat > "$UNITS/bao-guard.timer" <<'EOF'
# J. Apps crypto-contract 0.7.0 - daily guard run
[Unit]
Description=Daily OpenBao guard run

[Timer]
OnCalendar=*-*-* 06:30
RandomizedDelaySec=30m
Persistent=true

[Install]
WantedBy=timers.target
EOF
systemctl --user daemon-reload
systemctl --user enable --now bao-guard.timer >/dev/null

echo "==> First run"
systemctl --user start bao-guard.service || true
journalctl --user -u bao-guard.service -n 20 --no-pager -o cat | grep -v '^$' || true
systemctl --user list-timers bao-guard.timer --no-pager | head -2
