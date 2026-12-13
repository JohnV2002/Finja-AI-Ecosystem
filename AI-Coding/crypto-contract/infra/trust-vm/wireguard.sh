#!/usr/bin/env bash
# ============================================================================
# Project: J. Apps - AI-Coding Tooling
# Module: AI-Coding/crypto-contract / infra/trust-vm/wireguard.sh
# Author: J. Apps (JohnV2002 / Sodakiller1)
# Version: 0.4.0
# Description: Point-to-point WireGuard (with PSK) between the trust VM and an off-site hub.
# New in v0.1.0: keygen/up modes; keys stay on their host; tunnel only reaches the OpenBao API.
# Copyright (c) 2026 J. Apps - Licensed under the MIT License.
# ============================================================================
#
# Run as root on each host, values from the environment:
#   MODE=keygen [MAKE_PSK=1] bash -s          -> prints this host's public key only
#   (copy /etc/wireguard/wg0.psk host-to-host through a pipe, never through a terminal)
#   MODE=up ROLE=trust WG_ADDR=<a>/24 PEER_PUB=<key> PEER_ADDR=<b> ENDPOINT=<host>:<port> bash -s
#   MODE=up ROLE=hub   WG_ADDR=<b>/24 PEER_PUB=<key> PEER_ADDR=<a> LISTEN_PORT=<port>     bash -s
# The trust side dials out (no inbound port at home) and only allows the hub to reach
# TCP 8200. The hub drops every new connection arriving from the tunnel.
set -euo pipefail
: "${MODE:?keygen or up}"
export DEBIAN_FRONTEND=noninteractive
WG=/etc/wireguard

command -v wg >/dev/null || apt-get install -y -q wireguard-tools >/dev/null
install -d -m 700 "$WG"
umask 077

if [ "$MODE" = keygen ]; then
    [ -s "$WG/wg0.key" ] || wg genkey > "$WG/wg0.key"
    if [ "${MAKE_PSK:-0}" = 1 ] && [ ! -s "$WG/wg0.psk" ]; then wg genpsk > "$WG/wg0.psk"; fi
    wg pubkey < "$WG/wg0.key"
    exit 0
fi

: "${ROLE:?trust or hub}" "${WG_ADDR:?}" "${PEER_PUB:?}" "${PEER_ADDR:?}"
[ -s "$WG/wg0.key" ] && [ -s "$WG/wg0.psk" ] || { echo "ABORT: key or psk missing" >&2; exit 1; }

{
    echo "# Managed by crypto-contract infra/trust-vm/wireguard.sh (role: $ROLE)"
    echo "[Interface]"
    echo "Address = $WG_ADDR"
    [ -n "${LISTEN_PORT:-}" ] && echo "ListenPort = $LISTEN_PORT"
    echo "PostUp = wg set %i private-key $WG/wg0.key peer $PEER_PUB preshared-key $WG/wg0.psk"
    if [ "$ROLE" = hub ]; then
        echo "PostUp = iptables -I INPUT 1 -i %i -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT; iptables -I INPUT 2 -i %i -j DROP"
        echo "PostUp = iptables -I FORWARD 1 -i %i -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT; iptables -I FORWARD 2 -i %i -j DROP"
        echo "PreDown = iptables -D INPUT -i %i -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT; iptables -D INPUT -i %i -j DROP"
        echo "PreDown = iptables -D FORWARD -i %i -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT; iptables -D FORWARD -i %i -j DROP"
    fi
    echo
    echo "[Peer]"
    echo "PublicKey = $PEER_PUB"
    echo "AllowedIPs = $PEER_ADDR/32"
    [ -n "${ENDPOINT:-}" ] && echo "Endpoint = $ENDPOINT"
    [ "$ROLE" = trust ] && echo "PersistentKeepalive = 25"
} > "$WG/wg0.conf"

if [ "$ROLE" = trust ]; then
    ufw allow in on wg0 from "$PEER_ADDR" to "${WG_ADDR%/*}" port 8200 proto tcp comment 'OpenBao API from hub via WireGuard' >/dev/null
fi

systemctl enable wg-quick@wg0 >/dev/null 2>&1
systemctl restart wg-quick@wg0
wg show wg0 | grep -E 'interface|public key|peer|endpoint|allowed ips|latest handshake|transfer' | sed 's/^ *//'
