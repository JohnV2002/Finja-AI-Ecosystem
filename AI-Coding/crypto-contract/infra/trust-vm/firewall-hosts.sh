#!/usr/bin/env bash
# ============================================================================
# Project: J. Apps - AI-Coding Tooling
# Module: AI-Coding/crypto-contract / infra/trust-vm/firewall-hosts.sh
# Author: J. Apps (JohnV2002 / Sodakiller1)
# Version: 0.5.0
# Description: Narrows the trust VM's ufw rules from "whole LAN" to named hosts,
#   with an automatic rollback unless the change is confirmed.
# New in v0.5.0: first version. SSH and the OpenBao API (8200) only from listed
#   IPv4 hosts; the WireGuard hub rule on wg0 and the default deny stay untouched.
# Copyright (c) 2026 J. Apps - Licensed under the MIT License.
# ============================================================================
#
# Run as root on the trust VM, values from the environment:
#   MODE=apply   LAN_CIDR=<lan>/24 SSH_FROM="<ip> <ip>" BAO_FROM="<ip> <ip> <ip>" bash -s
#                -> saves the current rules, arms a rollback in ROLLBACK_SECONDS (300),
#                   adds one rule per host, removes the LAN-wide rules for 22 and 8200
#   MODE=confirm bash -s   -> keeps the new rules (cancels the rollback)
#   MODE=rollback bash -s  -> restores the saved rules now
# Test SSH and OpenBao from every listed host between apply and confirm.
set -euo pipefail
: "${MODE:?apply, confirm or rollback}"
SAVE=/root/ufw-before-hosts
UNIT=ufw-hosts-rollback
IPV4='^((25[0-5]|2[0-4][0-9]|1?[0-9]?[0-9])\.){3}(25[0-5]|2[0-4][0-9]|1?[0-9]?[0-9])$'

restore() {
    [ -f "$SAVE/user.rules" ] || { echo "no saved rules in $SAVE" >&2; exit 1; }
    install -m 640 "$SAVE/user.rules" /etc/ufw/user.rules
    install -m 640 "$SAVE/user6.rules" /etc/ufw/user6.rules
    ufw reload >/dev/null
    echo "restored the rules from before the change"
}

case "$MODE" in
    confirm)
        systemctl stop "$UNIT.timer" 2>/dev/null || true
        systemctl reset-failed "$UNIT.service" "$UNIT.timer" 2>/dev/null || true
        echo "kept the host rules; rollback cancelled (saved copy stays in $SAVE)"
        ufw status numbered
        exit 0 ;;
    rollback)
        systemctl stop "$UNIT.timer" 2>/dev/null || true
        restore
        ufw status numbered
        exit 0 ;;
    apply) ;;
    *) echo "MODE must be apply, confirm or rollback" >&2; exit 2 ;;
esac

: "${LAN_CIDR:?the LAN rule to replace, as harden.sh set it}" "${SSH_FROM:?}" "${BAO_FROM:?}"
for ip in $SSH_FROM $BAO_FROM; do
    [[ "$ip" =~ $IPV4 ]] || { echo "not an IPv4 address: $ip" >&2; exit 2; }
done
ufw status | grep -q "^Status: active" || { echo "ufw is not active; run harden.sh first" >&2; exit 1; }

install -d -m 700 "$SAVE"
cp -p /etc/ufw/user.rules /etc/ufw/user6.rules "$SAVE/"
systemctl stop "$UNIT.timer" 2>/dev/null || true
systemctl reset-failed "$UNIT.service" "$UNIT.timer" 2>/dev/null || true
systemd-run --quiet --unit="$UNIT" --on-active="${ROLLBACK_SECONDS:-300}" \
    /bin/sh -c "install -m 640 $SAVE/user.rules /etc/ufw/user.rules && \
                install -m 640 $SAVE/user6.rules /etc/ufw/user6.rules && ufw reload"
echo "rollback armed: rules return in ${ROLLBACK_SECONDS:-300} s unless MODE=confirm runs"

for ip in $SSH_FROM; do
    ufw allow from "$ip" to any port 22 proto tcp comment 'SSH from a named host' >/dev/null
done
for ip in $BAO_FROM; do
    ufw allow from "$ip" to any port 8200 proto tcp comment 'OpenBao API from a named host' >/dev/null
done
ufw delete allow from "$LAN_CIDR" to any port 22 proto tcp >/dev/null || true
ufw delete allow from "$LAN_CIDR" to any port 8200 proto tcp >/dev/null || true
ufw status numbered
